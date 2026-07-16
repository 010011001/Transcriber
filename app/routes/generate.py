"""Generation routes for post-transcription content generation."""
import json
import logging
from typing import Optional, List, Dict

from fastapi import APIRouter, HTTPException, Depends, Request
from pydantic import BaseModel

from app.models import (
    AnalysisResult,
    GenerationRequest,
    GenerationResponse,
    GenerationType,
    SuggestedAction,
    TaskStatus,
)
from app.middleware.auth import require_auth
from app.services.access_control import require_service, Service
from app.services.user_service import get_user_profile, consume_ai_card, check_ai_card_limit

# Consolidated inline imports
from app.routes.status import _get_task_from_supabase
from app.services.generation_service import (
    analyze_transcript as service_analyze_transcript,
    generate_action_content as service_generate_action_content,
    generate_content as service_generate_content,
)
from app.repositories.task_repository import (
    get_analysis as service_get_analysis,
    get_generated_content as service_get_generated_content,
)
from app.services.notification_service import create_notification
from app.services.redis_service import get_redis_client, get_task
from app.services.supabase_client import get_supabase_client
from app.services.synthesis_service import (
    _get_task_transcript,
    _save_content_type_to_db,
    detect_content_type as detect_content_type_svc,
    detect_transcript_language,
    generate_card,
    generate_card_new_version,
    generate_custom,
    get_all_card_states,
    get_cached_translation,
    get_card_versions,
    get_cards_for_content_type,
    get_transcription_db_id,
    get_translation_with_language,
    get_user_card_preference,
    has_user_paid_translation,
    record_user_paid_translation,

    save_user_card_preference,
    transcript_text_for_detection,
    translate_transcript_to_english,
)
from app.services.user_service import consume_transcription_credit, get_available_credits
from app.repositories.task_repository import _get_redis_client, _task_key, _decode

def _get_canonical_video_id(task_id: str) -> str | None:
    try:
        client = _get_redis_client()
        val = client.hget(_task_key(task_id), "canonical_video_id")
        return _decode(val) if val else None
    except Exception:
        return None


def _authorize_generate_read(task_id: str, user: dict) -> str:
    """IDOR guard for every /generate/* endpoint that returns task-derived data.

    Mirror of the /status/{task_id} fix: a transcript and everything derived
    from it (analysis, AI cards, translations, generated content) may only be
    read by the task's owner or an explicitly granted in-flight dedup watcher.
    Everyone else — including a stranger who guessed or leaked the task_id —
    gets a 404 identical to "no such task", so the endpoint is not an
    existence oracle.

    Loads the task exactly like status.py: Redis hash first (live/recent),
    Supabase fallback for older completed transcripts past the 7-day TTL.
    Returns the role ("owner"/"watcher") on allow; raises 404 on deny or when
    the task cannot be found in either store.
    """
    from app.services.status_auth import authorize_task_read

    task = get_task(task_id)
    if task is None:
        task = _get_task_from_supabase(task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="Task not found")

    role = authorize_task_read(task, task_id, user.get("sub"))
    if role is None:
        raise HTTPException(status_code=404, detail="Task not found")
    return role


logger = logging.getLogger(__name__)

router = APIRouter(prefix="/generate", tags=["generation"])


# Studio AI cards gate: re-exported under the legacy name for any other
# callers in this file that still reference it directly. Implementation
# is now centralized in app.services.access_control.
require_paid_tier = require_service(Service.STUDIO_AI_CARDS)


class CardDefinition(BaseModel):
    """Definition of a synthesis card."""
    id: str
    label: str


class ContentTypeDetectionResponse(BaseModel):
    """Response model for content type detection."""
    content_type: str
    confidence: float
    cached: bool = False
    cards: List[CardDefinition]


class CardVersionItem(BaseModel):
    version: int
    content: str

class CardGenerationResponse(BaseModel):
    """Response model for card generation."""
    card_id: str
    label: str
    versions: List[CardVersionItem]
    user_last_version: int
    new_version_generated: bool


class CustomGenerationRequest(BaseModel):
    """Request model for custom generation."""
    prompt: str


class CustomGenerationResponse(BaseModel):
    """Response model for custom generation."""
    content: str


# IMPORTANT: Specific routes MUST be defined before /{task_id} to avoid route conflicts
@router.post("/analyze/{task_id}", response_model=AnalysisResult)
def analyze_transcript(task_id: str, user=Depends(require_auth)):
    """Analyze a transcript to detect content type and suggest relevant actions.

    Retrieves the transcript from Redis, sends it to Ollama for analysis,
    stores the result in Redis, and returns structured analysis.
    """
    _authorize_generate_read(task_id, user)

    try:
        result = service_analyze_transcript(task_id)
        return AnalysisResult(**result)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/analyze/{task_id}", response_model=AnalysisResult)
def get_analysis(task_id: str, user=Depends(require_auth)):
    """Retrieve previously stored analysis result for a task."""
    _authorize_generate_read(task_id, user)

    try:
        result = service_get_analysis(task_id)
        return AnalysisResult(**result)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# ─── Shared content-type resolution helper ───────────────────────────────────
_VALID_DETECTED_TYPES = {
    "meeting", "podcast", "interview", "lecture", "tutorial",
    "blog", "news", "documentary", "sales_pitch", "client_discovery",
    "legal_financial", "coaching", "reaction", "sermon", "music",
    "casual_call", "generic",
}


def _resolve_content_type(task_id: str, transcript: str) -> ContentTypeDetectionResponse:
    """Two-layer content type resolver used by all card endpoints.

    Layer 1 — DB cache (shared across users via get_transcription_db_id).
    Layer 2 — Live Ollama detection (saves result to DB at confidence >= 0.6).
    """

    # Layer 1: shared DB cache
    try:
        supabase = get_supabase_client()
        db_id = get_transcription_db_id(task_id)
        db_row = (
            supabase.table("transcriptions")
            .select("content_type, content_type_confidence")
            .eq("id", db_id)
            .limit(1)
            .execute()
        )
        if db_row.data and db_row.data[0].get("content_type") in _VALID_DETECTED_TYPES:
            cached_type = db_row.data[0]["content_type"]
            cached_confidence = float(db_row.data[0].get("content_type_confidence") or 0.0)
            if cached_confidence >= 0.6:
                cards = get_cards_for_content_type(cached_type)
                return ContentTypeDetectionResponse(
                    content_type=cached_type,
                    confidence=cached_confidence,
                    cached=True,
                    cards=[CardDefinition(id=c["id"], label=c["label"]) for c in cards],
                )
    except Exception as cache_err:
        logger.warning(f"DB cache lookup failed for task {task_id}: {cache_err}")

    # Layer 2: live Ollama detection
    try:
        detection_result = detect_content_type_svc(transcript)
        content_type = detection_result.get("type", "generic")
        confidence = float(detection_result.get("confidence", 0.0))

        if confidence >= 0.6:
            _save_content_type_to_db(task_id, content_type, confidence)

        cards = get_cards_for_content_type(content_type)
        return ContentTypeDetectionResponse(
            content_type=content_type,
            confidence=confidence,
            cached=False,
            cards=[CardDefinition(id=c["id"], label=c["label"]) for c in cards],
        )
    except Exception as e:
        logger.error(f"Live detection failed for task {task_id}: {e}")
        return ContentTypeDetectionResponse(
            content_type="generic",
            confidence=0.0,
            cached=False,
            cards=[CardDefinition(id=c["id"], label=c["label"]) for c in get_cards_for_content_type("generic")],
        )


# ─── Routes ───────────────────────────────────────────────────────────────────

@router.get("/detect-type/{task_id}", response_model=ContentTypeDetectionResponse)
def get_content_type(task_id: str, user=Depends(require_auth)):
    """Detect content type and return the matching card definitions."""
    _authorize_generate_read(task_id, user)

    transcript = _get_task_transcript(task_id)
    if not transcript:
        raise HTTPException(status_code=404, detail="Transcript not found")

    return _resolve_content_type(task_id, transcript_text_for_detection(transcript))



@router.get("/card/{task_id}/{card_id}", response_model=CardGenerationResponse)
def generate_synthesis_card(task_id: str, card_id: str, user=Depends(require_paid_tier)):
    """Generate a specific synthesis card for a task.

    Require auth and get transcript from Redis or Supabase.
    Get card definition from CARD_TEMPLATES and call generate_card().
    """
    _authorize_generate_read(task_id, user)

    transcript = _get_task_transcript(task_id)
    if not transcript:
        raise HTTPException(status_code=404, detail="Transcript not found")

    # Get task to get user_id and content type
    task_data = get_task(task_id)
    if not task_data:
        task_data = _get_task_from_supabase(task_id)

    if not task_data:
        raise HTTPException(status_code=404, detail="Task not found")

    user_id = task_data.get("user_id")
    if not user_id:
        raise HTTPException(status_code=400, detail="User ID not found in task")

    # Detect content type to get card definitions (using consistent shared cache)
    try:
        detection_result = _resolve_content_type(
            task_id, transcript_text_for_detection(transcript)
        )
        content_type = detection_result.content_type
        cards = detection_result.cards
    except Exception as e:
        logger.error(f"Error resolving content type for card endpoint: {e}")
        content_type = "generic"
        cards = get_cards_for_content_type("generic")
        cards = [CardDefinition(id=c["id"], label=c["label"]) for c in cards]

    # Find the card label
    card_label = next((card.label for card in cards if card.id == card_id), card_id)

    try:
        result = generate_card(
            task_id=task_id,
            card_id=card_id,
            card_label=card_label,
            content_type=content_type,
            transcript=transcript,
            user_id=user_id
        )
        # ✅ Deduct AI card credit only after confirmed successful generation
        try:
            consume_ai_card(user["sub"])
        except ValueError as e:
            raise HTTPException(status_code=402, detail={
                "error": "ai_card_limit",
                "message": str(e)
            })
        user_last_version = get_user_card_preference(task_id, user.get("sub"), card_id)
        return CardGenerationResponse(
            card_id=card_id,
            label=card_label,
            versions=result["versions"],
            user_last_version=user_last_version,
            new_version_generated=result["new_version_generated"]
        )
    except HTTPException:
        raise
    except Exception as e:
        # ❌ Generation failed — no credits charged
        logger.error(f"Card generation failed for {task_id}/{card_id} (no credits charged): {e}")
        raise HTTPException(status_code=500, detail=str(e))

@router.get("/card-versions/{task_id}/{card_id}")
def get_card_versions_endpoint(task_id: str, card_id: str, user=Depends(require_paid_tier)):
    """
    Returns all cached versions for a card + user's last viewed version.
    """
    _authorize_generate_read(task_id, user)
    try:
        check_ai_card_limit(user.get("sub"))
    except ValueError as e:
        raise HTTPException(status_code=402, detail={
            "error": "ai_card_limit",
            "message": str(e)
        })


    versions = get_card_versions(task_id, card_id)
    user_last_version = get_user_card_preference(task_id, user.get("sub"), card_id)

    return {
        "card_id": card_id,
        "versions": versions,
        "user_last_version": user_last_version
    }

class CardPreferenceRequest(BaseModel):
    version: int

@router.post("/card-preference/{task_id}/{card_id}")
def save_card_preference(
    task_id: str,
    card_id: str,
    request: CardPreferenceRequest,
    user=Depends(require_paid_tier)
):
    """
    Saves the user's last viewed version for a card.
    """
    _authorize_generate_read(task_id, user)

    save_user_card_preference(task_id, user.get("sub"), card_id, request.version)
    return {"saved": True}

class NewVersionResponse(BaseModel):
    version: int
    content: str

@router.post("/card/{task_id}/{card_id}/new", response_model=NewVersionResponse)
def force_generate_new_version(task_id: str, card_id: str, user=Depends(require_paid_tier)):
    """
    Forces a new Ollama generation regardless of cache.
    """
    _authorize_generate_read(task_id, user)

    transcript = _get_task_transcript(task_id)
    if not transcript:
        raise HTTPException(status_code=404, detail="Transcript not found")

    task_data = get_task(task_id)
    if not task_data:
        task_data = _get_task_from_supabase(task_id)

    if not task_data:
        raise HTTPException(status_code=404, detail="Task not found")

    user_id = task_data.get("user_id")
    if not user_id:
        raise HTTPException(status_code=400, detail="User ID not found in task")

    try:
        detection_result = _resolve_content_type(
            task_id, transcript_text_for_detection(transcript)
        )
        content_type = detection_result.content_type
        card_label = next((c.label for c in detection_result.cards if c.id == card_id), card_id)
    except Exception:
        content_type = "generic"
        card_label = card_id

    try:
        result = generate_card_new_version(
            task_id=task_id,
            card_id=card_id,
            card_label=card_label,
            content_type=content_type,
            transcript=transcript,
            user_id=user_id
        )
        # ✅ Deduct AI card credit only after confirmed successful generation
        try:
            consume_ai_card(user["sub"])
        except ValueError as e:
            raise HTTPException(status_code=402, detail={
                "error": "ai_card_limit",
                "message": str(e)
            })

        # Send AI card notification
        try:
            create_notification(
                user_id=user["sub"],
                type="ai_card",
                title="AI card ready",
                message=f'Your "{card_label}" card has been generated.',
                link=f"/transcript/{task_id}",
            )
        except Exception:
            pass

        return NewVersionResponse(version=result["version"], content=result["content"])
    except HTTPException:
        raise
    except Exception as e:
        # ❌ Generation failed — no credits charged
        logger.error(f"New card version generation failed for {task_id}/{card_id} (no credits charged): {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/custom/{task_id}", response_model=CustomGenerationResponse)
def generate_custom_synthesis(task_id: str, request: CustomGenerationRequest, user=Depends(require_paid_tier)):
    """Generate custom content based on user prompt.

    Require auth, get transcript from Redis or Supabase, and call generate_custom().
    """
    _authorize_generate_read(task_id, user)

    transcript = _get_task_transcript(task_id)
    if not transcript:
        raise HTTPException(status_code=404, detail="Transcript not found")

    # Get task to get user_id
    task_data = get_task(task_id)
    if not task_data:
        task_data = _get_task_from_supabase(task_id)

    if not task_data:
        raise HTTPException(status_code=404, detail="Task not found")

    user_id = task_data.get("user_id")
    if not user_id:
        raise HTTPException(status_code=400, detail="User ID not found in task")

    try:
        content = generate_custom(
            task_id=task_id,
            user_prompt=request.prompt,
            transcript=transcript,
            user_id=user_id
        )
        # ✅ Deduct AI card credit only after confirmed successful generation
        try:
            consume_ai_card(user["sub"])
        except ValueError as e:
            raise HTTPException(status_code=402, detail={
                "error": "ai_card_limit",
                "message": str(e)
            })
        return CustomGenerationResponse(content=content)
    except HTTPException:
        raise
    except Exception as e:
        # ❌ Generation failed — no credits charged
        logger.error(f"Custom generation failed for {task_id} (no credits charged): {e}")
        raise HTTPException(status_code=500, detail=str(e))




# ── Language Detection ────────────────────────────────────────────────

class LanguageDetectionResponse(BaseModel):
    language: str
    code: str
    is_english: bool
    confidence: float
    cached: bool


@router.get("/detect-language/{task_id}",
            response_model=LanguageDetectionResponse)
def detect_language(task_id: str, user=Depends(require_auth)):
    """
    Silently detect the language of a transcript.
    Saves result to transcriptions.source_language if not already set.
    Called on TranscriptView load.
    """
    _authorize_generate_read(task_id, user)

    # Get transcript
    client = get_supabase_client()
    res = client.table("transcriptions").select("id, transcript, source_language, source_language_code").eq("task_id", task_id).limit(1).execute()
    if not res.data:
        raise HTTPException(status_code=404, detail="Transcript not found")
    transcription = res.data[0]

    # Check if already detected and cached in DB
    if transcription.get("source_language"):
        lang = transcription["source_language"]
        code = transcription.get("source_language_code", "??")
        return LanguageDetectionResponse(
            language=lang,
            code=code,
            is_english=(code == "en"),
            confidence=1.0,
            cached=True,
        )

    transcript_text = transcription.get("transcript", "")
    if not transcript_text:
        raise HTTPException(status_code=400, detail="No transcript text found")

    # Detect language
    result = detect_transcript_language(transcript_text)

    # Save to DB
    try:
        client = get_supabase_client()
        client.table("transcriptions").update({
            "source_language": result["language"],
            "source_language_code": result["code"],
        }).eq("task_id", task_id).execute()
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(f"Failed to save language detection: {e}")

    return LanguageDetectionResponse(
        language=result["language"],
        code=result["code"],
        is_english=result["is_english"],
        confidence=result["confidence"],
        cached=False,
    )


# ── Translation (async via background thread) ────────────────────────

class TranslationResponse(BaseModel):
    translated_text: Optional[str] = None
    cached: bool = False
    credits_used: float = 0.0
    status: str = "completed"  # "processing", "completed", "failed"
    message: Optional[str] = None


@router.post("/translate/{task_id}")
def translate_transcript(task_id: str, request: Request, user=Depends(require_auth)):
    """
    Translate a transcript to English.
    Returns immediately if cached. Otherwise kicks off background
    translation and returns status='processing' for the frontend to poll.
    """
    import logging
    import threading
    logger = logging.getLogger(__name__)

    _authorize_generate_read(task_id, user)

    # Get transcription
    client = get_supabase_client()
    res = client.table("transcriptions").select(
        "id, transcript, source_language, source_language_code, duration_seconds"
    ).eq("task_id", task_id).limit(1).execute()
    if not res.data:
        raise HTTPException(status_code=404, detail="Transcript not found")
    transcription = res.data[0]

    canonical_video_id = _get_canonical_video_id(task_id)

    transcript_text = transcription.get("transcript", "")
    if not transcript_text:
        raise HTTPException(status_code=400, detail="No transcript text found")

    source_language = transcription.get("source_language", "Unknown")
    source_language_code = transcription.get("source_language_code", "??")
    duration_seconds = transcription.get("duration_seconds", 0) or 0
    duration_minutes = duration_seconds / 60

    shared_db_id = get_transcription_db_id(task_id)
    # 2026-07-16 credit unit (1 cr = 5 min): value-equivalent to the old
    # 0.5/1.0 paid-credit prices, now whole numbers.
    credits_cost = 3.0 if duration_minutes < 30 else 6.0

    # ── Check if user already paid for this translation ────────────────
    user_already_paid = has_user_paid_translation(user["sub"], shared_db_id)

    # ── Credit check (skip if user already paid) ─────────────────────
    # Translation drains trial → sub → addon (never the daily file/URL pool),
    # so precheck against those pools only.
    if not user_already_paid:
        from app.services.user_service import get_paid_credits
        available = get_paid_credits(user["sub"])
        if available < credits_cost:
            raise HTTPException(status_code=402, detail={
                "error": "insufficient_credits",
                "message": f"Not enough credits. You need {credits_cost:g} credit(s) but have {round(available, 1)} usable for translation.",
            })

    # ── Check cache — return immediately if found ─────────────────────
    cached_translation = get_cached_translation(shared_db_id, canonical_video_id, user["sub"])
    if cached_translation:
        actual_credits_used = 0.0
        if not user_already_paid:
            try:
                consume_transcription_credit(user["sub"], amount=credits_cost)
                record_user_paid_translation(
                    user["sub"], shared_db_id, credits_cost,
                    translated_text=cached_translation,
                    source_language=source_language,
                    source_language_code=source_language_code
                )
                actual_credits_used = credits_cost
            except ValueError as e:
                raise HTTPException(status_code=402, detail={
                    "error": "insufficient_credits",
                    "message": str(e),
                })
        return TranslationResponse(
            translated_text=cached_translation,
            cached=True,
            credits_used=actual_credits_used,
            status="completed",
        )

    # ── Check if already translating ──────────────────────────────
    redis = get_redis_client()
    status_key = f"translate:{task_id}"
    current_status = redis.hget(status_key, "status")
    if current_status:
        cs = current_status.decode() if isinstance(current_status, bytes) else current_status
        if cs == "processing":
            return TranslationResponse(status="processing", message="Translation in progress...")

    # ── Mark as processing in Redis (credits deducted ONLY on success) ─
    redis.hset(status_key, mapping={"status": "processing", "result": ""})
    redis.expire(status_key, 1800)  # 30 min — enough for large multi-language translations

    access_token = request.headers.get("Authorization")
    if access_token and access_token.startswith("Bearer "):
        access_token = access_token.split(" ")[1]
    else:
        access_token = None

    user_sub = user["sub"]

    # ── Background thread ─────────────────────────────────────────
    def _run_translation(token: str = None):
        try:

            logger.info(f"[translate] Starting AI translation for task {task_id}, shared_db_id={shared_db_id}")

            translated = translate_transcript_to_english(
                transcript_text, source_language
            )

            logger.info(f"[translate] AI translation done for task {task_id}, length={len(translated) if translated else 0}")


            # Also save to global translation cache if we have a canonical video ID
            if canonical_video_id:
                try:
                    from app.services.supabase_client import get_supabase_client as _get_supa
                    _client = _get_supa()
                    _client.table("global_translation_cache").upsert({
                        "canonical_video_id": canonical_video_id,
                        "source_language": source_language,
                        "source_language_code": source_language_code,
                        "translated_text": translated,
                    }, on_conflict="canonical_video_id").execute()
                    logger.info(f"[translate] Saved to global_translation_cache for {canonical_video_id}")
                except Exception as e:
                    logger.warning(f"[translate] Failed to save global translation cache: {e}")

            logger.info(f"[translate] Cache saved for shared_db_id={shared_db_id}")

            # ✅ Deduct credits only after confirmed success
            try:
                consume_transcription_credit(user_sub, amount=credits_cost)
                # Record that this user has paid for this translation
                record_user_paid_translation(
                    user_sub, shared_db_id, credits_cost,
                    translated_text=translated,
                    source_language=source_language,
                    source_language_code=source_language_code
                )
            except Exception as credit_err:
                logger.warning(f"Credit deduction failed after successful translation: {credit_err}")
            r = get_redis_client()
            r.hset(status_key, mapping={
                "status": "completed",
                "result": translated,
                "credits_used": str(credits_cost),
            })
            r.expire(status_key, 600)
            logger.info(f"Translation completed for task {task_id}")

            # Send success notification
            try:
                create_notification(
                    user_id=user_sub,
                    type="translation",
                    title="Translation complete",
                    message="Your transcript has been translated to English.",
                    link=f"/transcript/{task_id}",
                )
            except Exception:
                pass
        except Exception as e:
            # ❌ Translation failed — no credits were charged, nothing to refund
            logger.error(f"Background translation failed (no credits charged): {e}", exc_info=True)
            r = get_redis_client()
            r.hset(status_key, mapping={"status": "failed", "result": str(e)})
            r.expire(status_key, 300)

            # Send failure notification
            try:
                create_notification(
                    user_id=user_sub,
                    type="translation",
                    title="Translation failed",
                    message="Translation failed. Please try again.",
                    link=f"/transcript/{task_id}",
                )
            except Exception:
                pass

    threading.Thread(target=_run_translation, args=(access_token,), daemon=True).start()

    return TranslationResponse(
        status="processing",
        message="Translation started...",
    )


@router.get("/translate-status/{task_id}")
def get_translation_status(task_id: str, user=Depends(require_auth)):
    """Poll for translation result."""
    _authorize_generate_read(task_id, user)

    redis = get_redis_client()
    status_key = f"translate:{task_id}"
    data = redis.hgetall(status_key)

    if not data:
        shared_db_id = get_transcription_db_id(task_id)
        canonical_video_id = _get_canonical_video_id(task_id)
        cached = get_cached_translation(shared_db_id, canonical_video_id, user["sub"])
        if cached:
            return TranslationResponse(
                translated_text=cached, cached=True, status="completed",
            )
        return TranslationResponse(status="not_found", message="No translation in progress")

    decoded = {}
    for k, v in data.items():
        key = k.decode() if isinstance(k, bytes) else k
        val = v.decode() if isinstance(v, bytes) else v
        decoded[key] = val

    status = decoded.get("status", "unknown")

    if status == "completed":
        redis.delete(status_key)
        return TranslationResponse(
            translated_text=decoded.get("result", ""),
            cached=False,
            credits_used=float(decoded.get("credits_used", "0")),
            status="completed",
        )
    elif status == "failed":
        redis.delete(status_key)
        return TranslationResponse(
            status="failed",
            message="Translation failed. Your credits have been refunded.",
        )
    else:
        return TranslationResponse(status="processing", message="Translation in progress...")

# ─── Restore State (batch endpoint for page load) ─────────────────────────────

@router.get("/restore-state/{task_id}")
def restore_transcript_state(task_id: str, user=Depends(require_auth)):
    """Return all persisted AI card + translation state in a single call.

    Used by the frontend on page load to auto-restore previously generated
    content without re-calling Ollama or charging credits.
    """
    _authorize_generate_read(task_id, user)

    user_id = user["sub"]

    # Batch-fetch all card versions + user preferences
    cards = {}
    try:
        cards = get_all_card_states(task_id, user_id)
    except Exception as e:
        logger.warning(f"Failed to restore card states for {task_id}: {e}")

    # Check if translation is available — global cache first, then per-user
    translation_data = None
    try:
        canonical_video_id = _get_canonical_video_id(task_id)
        shared_db_id = get_transcription_db_id(task_id)

        t = None

        # Check global translation cache first (shared across all users)
        if canonical_video_id:
            from app.services.supabase_client import get_supabase_client as _get_supa
            _client = _get_supa()
            global_result = _client.table("global_translation_cache") \
                .select("translated_text, source_language, source_language_code") \
                .eq("canonical_video_id", canonical_video_id) \
                .limit(1).execute()
            if global_result.data:
                t = global_result.data[0]

        # Fall back to per-user paid translation record
        if not t and has_user_paid_translation(user_id, shared_db_id):
            t = get_translation_with_language(user_id, shared_db_id)

        if t and t.get("translated_text"):
            translation_data = {
                "available": True,
                "translated_text": t["translated_text"],
                "source_language": t.get("source_language", "Unknown"),
                "source_language_code": t.get("source_language_code", "??"),
            }
    except Exception as e:
        logger.warning(f"Failed to restore translation for {task_id}: {e}")

    return {
        "cards": cards,
        "translation": translation_data,
    }


# WILDCARD ROUTES — must be LAST to avoid capturing specific routes above

@router.post("/{task_id}/action")
def generate_action_content(task_id: str, request: dict, user=Depends(require_auth)):
    """Execute a specific content generation action by action ID."""
    _authorize_generate_read(task_id, user)
    action_id = request.get("action_id")
    if not action_id:
        raise HTTPException(status_code=400, detail="action_id is required")


    try:
        result = service_generate_action_content(task_id, action_id)
        return result
    except ValueError as e:
        if "Unknown action_id" in str(e):
            raise HTTPException(status_code=400, detail=str(e))
        elif "Transcript not found" in str(e):
            raise HTTPException(status_code=404, detail=str(e))
        else:
            raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{task_id}/{action_type}", response_model=GenerationResponse)
def get_generated_content(task_id: str, action_type: str, user=Depends(require_auth)):
    """Retrieve previously generated content for a task."""
    _authorize_generate_read(task_id, user)

    try:
        # Convert string action_type to GenerationType enum
        try:
            gen_type = GenerationType(action_type)
        except ValueError:
            # If not a standard GenerationType, pass as string
            gen_type = action_type

        result = service_get_generated_content(task_id, gen_type)
        return GenerationResponse(**result)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/{task_id}", response_model=GenerationResponse)
def generate_content(task_id: str, request: GenerationRequest, user=Depends(require_auth)):
    """Generate content from a completed transcription.

    Retrieves the transcript from Redis, processes it through Ollama
    with the appropriate prompt, stores the result, and returns it.
    """
    _authorize_generate_read(task_id, user)
    canonical_video_id = _get_canonical_video_id(task_id)

    try:
        result = service_generate_content(task_id, request.action_type, canonical_video_id=canonical_video_id)
        return GenerationResponse(**result)
    except ValueError as e:
        if "Transcript not found" in str(e):
            raise HTTPException(status_code=404, detail=str(e))
        else:
            raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

