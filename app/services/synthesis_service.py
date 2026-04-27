"""Document synthesis service for context-aware content generation."""
import json as _json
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
    # ── New types (Part 3) ──────────────────────────────────────────────
    "lecture": [
        {"id": "study_notes",      "label": "Study notes"},
        {"id": "key_concepts",     "label": "Key concepts"},
        {"id": "quiz_questions",   "label": "Quiz questions"},
        {"id": "prerequisites",    "label": "Prerequisites"},
    ],
    "blog": [
        {"id": "blog_summary",     "label": "Blog summary"},
        {"id": "key_takeaways",    "label": "Key takeaways"},
        {"id": "social_posts",     "label": "Social posts"},
        {"id": "seo_keywords",     "label": "SEO keywords"},
    ],
    "documentary": [
        {"id": "overview",         "label": "Overview"},
        {"id": "key_themes",       "label": "Key themes"},
        {"id": "notable_quotes",   "label": "Notable quotes"},
        {"id": "further_reading",  "label": "Further reading"},
    ],
    "sales_pitch": [
        {"id": "pitch_summary",       "label": "Pitch summary"},
        {"id": "feature_list",        "label": "Feature list"},
        {"id": "objection_handler",   "label": "Objection handler"},
        {"id": "competitor_analysis", "label": "Competitor analysis"},
    ],
    "legal_financial": [
        {"id": "document_summary", "label": "Document summary"},
        {"id": "key_clauses",      "label": "Key clauses"},
        {"id": "risk_points",      "label": "Risk points"},
        {"id": "action_required",  "label": "Action required"},
    ],
    "coaching": [
        {"id": "session_summary",    "label": "Session summary"},
        {"id": "key_insights",       "label": "Key insights"},
        {"id": "action_plan",        "label": "Action plan"},
        {"id": "reflection_prompts", "label": "Reflection prompts"},
    ],
    "reaction": [
        {"id": "overview",          "label": "Overview"},
        {"id": "reactor_opinions",  "label": "Reactor's opinions"},
        {"id": "key_moments",       "label": "Key moments"},
        {"id": "verdict",           "label": "Verdict"},
    ],
    "sermon": [
        {"id": "message_summary",  "label": "Message summary"},
        {"id": "core_scriptures",  "label": "Core scriptures"},
        {"id": "key_points",       "label": "Key points"},
        {"id": "application",      "label": "Application"},
    ],
}


def _get_task_transcript(task_id: str) -> Optional[str]:
    """Retrieve transcript from Supabase."""
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        result = client.table("transcriptions").select("transcript").eq("task_id", task_id).execute()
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


def _save_content_type_to_db(task_id: str, content_type: str, confidence: float) -> None:
    """Persist detected content type to the transcriptions table (by shared db_id).

    Non-fatal — logs a warning and returns silently on failure.
    """
    try:
        client = get_supabase_client()
        db_id = get_transcription_db_id(task_id)
        
        # Update the shared transcription row
        client.table("transcriptions").update({
            "content_type": content_type,
            "content_type_confidence": confidence,
        }).eq("id", db_id).execute()
        
        # Also update the url_cache so future cached hits get the valid content_type
        result = client.table("transcriptions").select("source_url").eq("id", db_id).execute()
        if result.data and len(result.data) > 0 and result.data[0].get("source_url"):
            source_url = result.data[0].get("source_url")
            # The url_cache uses the exact source_url or canonical ID
            from app.services.transcription_service import extract_video_id
            canonical_id = extract_video_id(source_url)
            client.table("url_cache").update({
                "content_type": content_type
            }).eq("source_url", canonical_id).execute()
            
        logger.info(f"Cached content_type='{content_type}' (confidence={confidence:.2f}) for task {task_id} (db_id: {db_id})")
    except Exception as e:
        logger.warning(f"Failed to save content_type to DB for task {task_id}: {e}")


def detect_content_type(transcript: str) -> dict:
    """Send first 600 words of transcript to Ollama and classify its content type.

    Returns a dict with keys:
        - type (str): one of the 15 supported content types or "generic"
        - confidence (float): 0.0 – 1.0

    Falls back to {"type": "generic", "confidence": 0.0} on any failure.
    Confidence < 0.6 forces type to "generic" (low-confidence guard).
    """
    try:
        processor = OllamaProcessor()

        # Use first 800 words of transcript
        words = transcript.split()
        excerpt = " ".join(words[:800]) if len(words) > 800 else transcript

        prompt = f"""Read this transcript excerpt and classify it into exactly one of these categories:

  meeting          - team calls, standups, 1:1s, board meetings
  podcast          - interview shows, solo podcasts, audio shows
  interview        - job interviews, press interviews, profiles
  lecture          - university lectures, online courses, lessons
  tutorial         - how-to videos, walkthroughs, step-by-step demos
  blog             - video essays, article readings, opinion pieces
  news             - news reports, journalism, press briefings
  documentary      - explainers, investigative, nature docs
  sales_pitch      - product demos, pitch decks, sales calls
  client_discovery - discovery calls, requirements gathering
  legal_financial  - contracts, earnings calls, legal briefs
  coaching         - life coaching, therapy, mentoring sessions
  reaction         - react videos, commentary, reviews
  sermon           - religious talks, motivational speeches
  generic          - anything that does not clearly fit above

Return ONLY a JSON object like:
{{"type": "meeting", "confidence": 0.92}}

Do not return any other text.

Transcript:
{excerpt}"""

        system = """You are an expert content classifier with deep knowledge of media formats.
Analyze transcripts carefully and classify them accurately.
Always respond with ONLY valid JSON and nothing else.
No markdown, no code blocks, no explanation, no <think> tags."""

        result_text, _, _ = processor._generate(prompt, system)

        result_text = result_text.strip()
        # Strip think tags (Qwen3.5 thinking mode)
        import re
        result_text = re.sub(r'<think>.*?</think>', '', result_text, flags=re.DOTALL).strip()

        # Parse JSON — handle potential markdown code-fence wrapping
        json_str = result_text
        if json_str.startswith("```"):
            json_str = json_str.split("```")[1] if "```" in json_str else json_str
            json_str = json_str.strip()
        if not json_str.startswith("{"):
            start = json_str.find("{")
            end = json_str.rfind("}") + 1
            if start != -1 and end > 0:
                json_str = json_str[start:end]

        result = _json.loads(json_str)

        # Low-confidence guard
        if result.get("confidence", 0.0) < 0.6:
            result["type"] = "generic"

        return result

    except (_json.JSONDecodeError, ValueError) as e:
        logger.warning(f"Failed to parse content type JSON: {e}")
        return {"type": "generic", "confidence": 0.0}
    except Exception as e:
        logger.error(f"Content type detection failed: {e}")
        return {"type": "generic", "confidence": 0.0}


def get_transcription_db_id(task_id: str) -> Optional[str]:
    """Get the primary key id of a transcription from its task_id."""
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        result = client.table("transcriptions").select("id, source_url").eq("task_id", task_id).execute()
        if result.data and len(result.data) > 0:
            row = result.data[0]
            source_url = row.get("source_url")
            
            if source_url:
                # Extract canonical ID if possible
                from app.services.transcription_service import extract_video_id
                canonical_id = extract_video_id(source_url)
                
                # Find the oldest transcription matching this canonical ID to share card cache
                shared_result = client.table("transcriptions").select("id").ilike("source_url", f"%{canonical_id}%").order("created_at").limit(1).execute()
                if shared_result.data and len(shared_result.data) > 0:
                    return shared_result.data[0]["id"]
            
            return row["id"]
    except Exception as e:
        logger.error(f"Failed to get transcription id from Supabase: {e}")
    return task_id  # Fallback to task_id if not found


def get_card_versions(task_id: str, card_id: str) -> List[Dict[str, Any]]:
    """Get all versions of a card."""
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        db_id = get_transcription_db_id(task_id)
        result = client.table("generated_outputs") \
            .select("version, content") \
            .eq("transcription_id", db_id) \
            .eq("card_id", card_id) \
            .order("version", desc=False) \
            .execute()
            
        if result.data:
            return [{"version": r["version"], "content": r["content"]} for r in result.data]
        return []
    except Exception as e:
        logger.warning(f"Failed to fetch card versions for {card_id}: {e}")
        return []


def save_user_card_preference(task_id: str, user_id: str, card_id: str, version: int) -> bool:
    """Save which version the user is currently viewing for a card."""
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        db_id = get_transcription_db_id(task_id)

        # Use upsert or select + insert/update
        result = client.table("user_card_preferences") \
            .select("id") \
            .eq("transcription_id", db_id) \
            .eq("user_id", user_id) \
            .eq("card_id", card_id) \
            .execute()

        if result.data and len(result.data) > 0:
            client.table("user_card_preferences") \
                .update({"last_version": version, "updated_at": "now()"}) \
                .eq("id", result.data[0]["id"]) \
                .execute()
        else:
            client.table("user_card_preferences") \
                .insert({
                    "transcription_id": db_id,
                    "user_id": user_id,
                    "card_id": card_id,
                    "last_version": version
                }) \
                .execute()
        return True
    except Exception as e:
        logger.error(f"Failed to save user preference: {e}")
        return False


def get_user_card_preference(task_id: str, user_id: str, card_id: str) -> int:
    """Get the version a user was last viewing."""
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        db_id = get_transcription_db_id(task_id)

        result = client.table("user_card_preferences") \
            .select("last_version") \
            .eq("transcription_id", db_id) \
            .eq("user_id", user_id) \
            .eq("card_id", card_id) \
            .limit(1) \
            .execute()

        if result.data and len(result.data) > 0:
            return result.data[0].get("last_version", 0)
        return 0
    except Exception as e:
        logger.warning(f"Failed to fetch user preference for {card_id}: {e}")
        return 0

def generate_card_new_version(
    task_id: str,
    card_id: str,
    card_label: str,
    content_type: str,
    transcript: str,
    user_id: str
) -> dict:
    """
    Always calls Ollama — no cache check.
    Gets max version for (transcription_id, card_id).
    Inserts as max_version + 1.
    """
    processor = OllamaProcessor()
    content = processor.generate_synthesis_card(card_id, card_label, content_type, transcript)

    try:
        client = get_supabase_client()
        db_id = get_transcription_db_id(task_id)

        # Get current max version
        result = client.table("generated_outputs") \
            .select("version") \
            .eq("transcription_id", db_id) \
            .eq("card_id", card_id) \
            .order("version", desc=True) \
            .limit(1) \
            .execute()

        next_version = 1
        if result.data and len(result.data) > 0:
            next_version = result.data[0]["version"] + 1

        logger.info(f"Saving card {card_id} version {next_version} to generated_outputs")
        client.table("generated_outputs").insert({
            "transcription_id": db_id,
            "card_id": card_id,
            "version": next_version,
            "content": content,
            "content_type": content_type,
            "user_prompt": card_label,
            "user_id": user_id
        }).execute()

        return {"version": next_version, "content": content}

    except Exception as e:
        logger.warning(f"Failed to save new version for card {card_id}: {e}")
        return {"version": -1, "content": content}

def generate_card(
    task_id: str,
    card_id: str,
    card_label: str,
    content_type: str,
    transcript: str,
    user_id: str
) -> dict:
    """
    1. Query existing versions
    2. If versions exist → return them immediately
    3. If no versions → generate with Ollama → save as version 1
    """
    try:
        versions = get_card_versions(task_id, card_id)
        if versions:
            logger.info(f"Using {len(versions)} cached versions for card {card_id}")
            return {
                "versions": versions,
                "new_version_generated": False
            }

        # No versions found, generate first one
        logger.info(f"Generating initial version for card {card_id}")
        processor = OllamaProcessor()
        content = processor.generate_synthesis_card(card_id, card_label, content_type, transcript)

        try:
            client = get_supabase_client()
            db_id = get_transcription_db_id(task_id)
            logger.info(f"Saving card {card_id} version 1 to generated_outputs")
            client.table("generated_outputs").insert({
                "transcription_id": db_id,
                "card_id": card_id,
                "version": 1,
                "content": content,
                "content_type": content_type,
                "user_prompt": card_label,
                "user_id": user_id
            }).execute()
        except Exception as save_err:
            logger.warning(f"Failed to cache initial card {card_id} to Supabase: {save_err}")

        return {
            "versions": [{"version": 1, "content": content}],
            "new_version_generated": True
        }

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
    """Generate content based on user's custom prompt.

    Ollama prompt:
    "Based on the following transcript, {user_prompt}

    Transcript: {transcript}"

    Do NOT cache custom generations.
    Return content directly.
    """
    try:
        processor = OllamaProcessor()
        content = processor.generate_custom_synthesis(user_prompt, transcript)
        return content
    except Exception as e:
        logger.error(f"Custom generation failed: {e}")
        raise ProcessingError(f"Failed to generate custom content: {str(e)}")


def get_cards_for_content_type(content_type: str) -> List[Dict[str, str]]:
    """Get card definitions for a specific content type."""
    return CARD_TEMPLATES.get(content_type, CARD_TEMPLATES["generic"])
