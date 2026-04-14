"""Generation routes for post-transcription content generation."""
import json
import logging
from typing import Optional, List, Dict

from fastapi import APIRouter, HTTPException, Depends
from pydantic import BaseModel

from app.models import (
    ActionType,
    AnalysisResult,
    GenerationRequest,
    GenerationResponse,
    GenerationType,
    SuggestedAction,
    TaskStatus,
)
from app.middleware.auth import require_auth

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/generate", tags=["generation"])


class CardDefinition(BaseModel):
    """Definition of a synthesis card."""
    id: str
    label: str


class ContentTypeDetectionResponse(BaseModel):
    """Response model for content type detection."""
    content_type: str
    confidence: float
    cards: List[CardDefinition]


class CardGenerationResponse(BaseModel):
    """Response model for card generation."""
    card_id: str
    label: str
    content: str


class CustomGenerationRequest(BaseModel):
    """Request model for custom generation."""
    prompt: str


class CustomGenerationResponse(BaseModel):
    """Response model for custom generation."""
    content: str


# IMPORTANT: Specific routes MUST be defined before /{task_id} to avoid route conflicts
@router.post("/analyze/{task_id}", response_model=AnalysisResult)
async def analyze_transcript(task_id: str):
    """Analyze a transcript to detect content type and suggest relevant actions.

    Retrieves the transcript from Redis, sends it to Ollama for analysis,
    stores the result in Redis, and returns structured analysis.
    """
    from app.services.generation_service import analyze_transcript as service_analyze_transcript

    try:
        result = service_analyze_transcript(task_id)
        return AnalysisResult(**result)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/analyze/{task_id}", response_model=AnalysisResult)
async def get_analysis(task_id: str):
    """Retrieve previously stored analysis result for a task."""
    from app.services.generation_service import get_analysis as service_get_analysis

    try:
        result = service_get_analysis(task_id)
        return AnalysisResult(**result)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/detect-type/{task_id}", response_model=ContentTypeDetectionResponse)
async def detect_content_type(task_id: str, user=Depends(require_auth)):
    """Detect content type and return relevant card definitions.

    Require auth and get transcript from Redis or Supabase by task_id.
    Call detect_content_type(transcript) and return cards for that type.
    """
    from app.services.synthesis_service import detect_content_type, _get_task_transcript, get_cards_for_content_type

    transcript = _get_task_transcript(task_id)
    if not transcript:
        raise HTTPException(status_code=404, detail="Transcript not found")

    try:
        detection_result = await detect_content_type(transcript)
        content_type = detection_result["type"]
        confidence = detection_result["confidence"]

        # Get card definitions for this content type
        cards = get_cards_for_content_type(content_type)

        return ContentTypeDetectionResponse(
            content_type=content_type,
            confidence=confidence,
            cards=[CardDefinition(id=card["id"], label=card["label"]) for card in cards]
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/card/{task_id}/{card_id}", response_model=CardGenerationResponse)
async def generate_synthesis_card(task_id: str, card_id: str, user=Depends(require_auth)):
    """Generate a specific synthesis card for a task.

    Require auth and get transcript from Redis or Supabase.
    Get card definition from CARD_TEMPLATES and call generate_card().
    """
    from app.services.synthesis_service import generate_card, _get_task_transcript, get_cards_for_content_type
    from app.services.redis_service import get_task

    transcript = _get_task_transcript(task_id)
    if not transcript:
        raise HTTPException(status_code=404, detail="Transcript not found")

    # Get task to get user_id and content type
    task_data = get_task(task_id)
    if not task_data:
        raise HTTPException(status_code=404, detail="Task not found")

    user_id = task_data.get("user_id")
    if not user_id:
        raise HTTPException(status_code=400, detail="User ID not found in task")

    # Detect content type to get card definitions
    try:
        from app.services.synthesis_service import detect_content_type
        detection_result = await detect_content_type(transcript)
        content_type = detection_result["type"]
    except Exception:
        content_type = "generic"

    # Find the card label
    cards = get_cards_for_content_type(content_type)
    card_label = next((card["label"] for card in cards if card["id"] == card_id), card_id)

    try:
        content = await generate_card(
            task_id=task_id,
            card_id=card_id,
            card_label=card_label,
            content_type=content_type,
            transcript=transcript,
            user_id=user_id
        )

        return CardGenerationResponse(
            card_id=card_id,
            label=card_label,
            content=content
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/custom/{task_id}", response_model=CustomGenerationResponse)
async def generate_custom_synthesis(task_id: str, request: CustomGenerationRequest, user=Depends(require_auth)):
    """Generate custom content based on user prompt.

    Require auth, get transcript from Redis or Supabase, and call generate_custom().
    """
    from app.services.synthesis_service import generate_custom, _get_task_transcript
    from app.services.redis_service import get_task

    transcript = _get_task_transcript(task_id)
    if not transcript:
        raise HTTPException(status_code=404, detail="Transcript not found")

    # Get task to get user_id
    task_data = get_task(task_id)
    if not task_data:
        raise HTTPException(status_code=404, detail="Task not found")

    user_id = task_data.get("user_id")
    if not user_id:
        raise HTTPException(status_code=400, detail="User ID not found in task")

    try:
        content = await generate_custom(
            task_id=task_id,
            user_prompt=request.prompt,
            transcript=transcript,
            user_id=user_id
        )

        return CustomGenerationResponse(content=content)
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# WILDCARD ROUTES — must be LAST to avoid capturing specific routes above
@router.post("/{task_id}/action")
async def generate_action_content(task_id: str, request: dict):
    """Execute a specific content generation action by action ID."""
    action_id = request.get("action_id")
    if not action_id:
        raise HTTPException(status_code=400, detail="action_id is required")

    from app.services.generation_service import generate_action_content as service_generate_action_content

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
async def get_generated_content(task_id: str, action_type: str):
    """Retrieve previously generated content for a task."""
    from app.services.generation_service import get_generated_content as service_get_generated_content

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
async def generate_content(task_id: str, request: GenerationRequest):
    """Generate content from a completed transcription.

    Retrieves the transcript from Redis, processes it through Ollama
    with the appropriate prompt, stores the result, and returns it.
    """
    from app.services.generation_service import generate_content as service_generate_content

    try:
        result = service_generate_content(task_id, request.action_type)
        return GenerationResponse(**result)
    except ValueError as e:
        if "Transcript not found" in str(e):
            raise HTTPException(status_code=404, detail=str(e))
        else:
            raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))

