"""Document synthesis service for context-aware content generation."""
import json
import logging
from typing import Dict, Any, List, Optional

from app.config import settings
from app.services.ollama_processor import OllamaProcessor
from app.services.supabase_client import get_supabase_client
from app.services.redis_service import get_redis_client
from app.services.exceptions import ProcessingError, NotFoundError

logger = logging.getLogger(__name__)

# Card templates per content type
CARD_TEMPLATES = {
    "news": [
        {"id": "news_summary",     "label": "News Summary"},
        {"id": "key_facts",        "label": "Key Facts"},
        {"id": "opinion_analysis", "label": "Opinion Analysis"},
        {"id": "timeline",         "label": "Timeline"},
    ],
    "meeting": [
        {"id": "meeting_summary",  "label": "Meeting Summary"},
        {"id": "action_items",     "label": "Action Items"},
        {"id": "decisions",        "label": "Decisions Made"},
        {"id": "next_steps",       "label": "Next Steps"},
    ],
    "project": [
        {"id": "project_overview", "label": "Project Overview"},
        {"id": "key_points",       "label": "Key Points"},
        {"id": "phases",           "label": "Project Phases"},
        {"id": "risks",            "label": "Risks & Concerns"},
    ],
    "client_discovery": [
        {"id": "meeting_summary",  "label": "Meeting Summary"},
        {"id": "client_needs",     "label": "Client Requirements"},
        {"id": "proposal_points",  "label": "Proposal Points"},
        {"id": "cost_estimate",    "label": "Budget Indicators"},
    ],
    "tutorial": [
        {"id": "summary",          "label": "Summary"},
        {"id": "key_steps",        "label": "Key Steps"},
        {"id": "prerequisites",    "label": "Prerequisites"},
        {"id": "tips",             "label": "Tips & Warnings"},
    ],
    "interview": [
        {"id": "overview",         "label": "Overview"},
        {"id": "key_quotes",       "label": "Key Quotes"},
        {"id": "main_topics",      "label": "Main Topics"},
        {"id": "conclusions",      "label": "Conclusions"},
    ],
    "podcast": [
        {"id": "episode_summary",  "label": "Episode Summary"},
        {"id": "key_takeaways",    "label": "Key Takeaways"},
        {"id": "guest_insights",   "label": "Guest Insights"},
        {"id": "topics",           "label": "Topics Covered"},
    ],
    "generic": [
        {"id": "summary",          "label": "Summary"},
        {"id": "key_points",       "label": "Key Points"},
        {"id": "notable_quotes",   "label": "Notable Quotes"},
    ],
}


def _get_task_transcript(task_id: str) -> Optional[str]:
    """Retrieve transcript from Supabase."""
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        result = client.table("transcriptions").select("transcript").eq("id", task_id).execute()
        if result.data and len(result.data) > 0:
            return result.data[0].get("transcript")
    except Exception as e:
        logger.error(f"Failed to get transcript from Supabase: {e}")
        
    # Fallback to redis if not yet in Supabase (during active processing)
    try:
        client = get_redis_client()
        key = f"task:{task_id}"
        transcript = client.hget(key, "transcript")
        if transcript:
            return transcript.decode('utf-8') if isinstance(transcript, bytes) else transcript
    except Exception:
        pass
        
    return None


def detect_content_type(transcript: str) -> dict:
    """
    Send first 600 words of transcript to Ollama.
    Ask it to classify the content type.
    
    Prompt to use:
    "Read this transcript excerpt and classify it into exactly 
    one of these categories: news, meeting, project, tutorial, 
    interview, podcast, client_discovery, generic.
    
    Return ONLY a JSON object like:
    {"type": "meeting", "confidence": 0.92}
    
    Transcript: {excerpt}"
    
    Parse the JSON response.
    If parsing fails or confidence < 0.6, return {"type": "generic"}
    """
    try:
        processor = OllamaProcessor(host=settings.OLLAMA_HOST)
        result = processor.detect_content_type(transcript)
        
        # Validate confidence threshold
        if result.get("confidence", 0.0) < 0.6:
            result["type"] = "generic"
            
        return result
    except Exception as e:
        logger.error(f"Content type detection failed: {e}")
        return {"type": "generic", "confidence": 0.0}


def generate_card(
    task_id: str, 
    card_id: str, 
    card_label: str,
    content_type: str,
    transcript: str,
    user_id: str
) -> str:
    """
    1. Check generated_outputs table first
       SELECT content FROM generated_outputs 
       WHERE task_id = task_id AND action_id = card_id AND user_id = user_id
       If found → return cached content immediately
    
    2. If not found → generate with Ollama using card-specific prompt
    
    3. Save to generated_outputs:
       transcription_id, user_id, action_id=card_id, 
       action_label=card_label, content_type=content_type, content
    
    4. Return generated content
    """
    try:
        # 1. Check cache first
        cached_content = None
        try:
            client = get_supabase_client()
            result = client.table("generated_outputs").select("content").eq(
                "transcription_id", task_id
            ).eq("action_id", card_id).eq("user_id", user_id).limit(1).execute()
            
            if result.data and len(result.data) > 0:
                cached_content = result.data[0].get("content")
        except Exception as cache_err:
            logger.warning(f"Cache lookup failed for card {card_id}: {cache_err}")
        
        if cached_content:
            logger.info(f"Using cached content for card {card_id}")
            return cached_content
        
        # 2. Generate new content
        logger.info(f"Generating new content for card {card_id}")
        processor = OllamaProcessor(host=settings.OLLAMA_HOST)
        content = processor.generate_synthesis_card(card_id, card_label, content_type, transcript)
        
        # 3. Save to cache (non-fatal — don't block returning content on DB errors)
        try:
            client = get_supabase_client()
            client.table("generated_outputs").insert({
                "transcription_id": task_id,
                "user_id": user_id,
                "action_id": card_id,
                "action_label": card_label,
                "content_type": content_type,
                "content": content
            }).execute()
        except Exception as save_err:
            logger.warning(f"Failed to cache card {card_id} to Supabase: {save_err}")
        
        return content
        
    except ProcessingError:
        raise
    except Exception as e:
        logger.error(f"Card generation failed for {card_id}: {e}")
        raise ProcessingError(f"Failed to generate card {card_id}: {str(e)}")


def generate_custom(
    task_id: str,
    user_prompt: str,
    transcript: str,
    user_id: str
) -> str:
    """
    Generate content based on user's custom prompt.
    
    Ollama prompt:
    "Based on the following transcript, {user_prompt}
    
    Transcript: {transcript}"
    
    Do NOT cache custom generations.
    Return content directly.
    """
    try:
        processor = OllamaProcessor(host=settings.OLLAMA_HOST)
        content = processor.generate_custom_synthesis(user_prompt, transcript)
        return content
    except Exception as e:
        logger.error(f"Custom generation failed: {e}")
        raise ProcessingError(f"Failed to generate custom content: {str(e)}")


def get_cards_for_content_type(content_type: str) -> List[Dict[str, str]]:
    """Get card definitions for a specific content type."""
    return CARD_TEMPLATES.get(content_type, CARD_TEMPLATES["generic"])
