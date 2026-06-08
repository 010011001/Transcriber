"""Document synthesis service for context-aware content generation."""
import json as _json
import logging
import re
from typing import Dict, Any, List, Optional

from app.config import settings
from app.services.ollama_processor import OllamaProcessor
from app.services.supabase_client import get_supabase_client
from app.services.redis_service import get_redis_client
from app.services.exceptions import ProcessingError, NotFoundError

logger = logging.getLogger(__name__)

from datetime import datetime, timedelta, timezone

def _seven_days_ago() -> str:
    return (datetime.now(timezone.utc) - timedelta(days=7)).isoformat()

# Live transcripts store one sentence per line: [MM:SS] or [HH:MM:SS] text
_LIVE_TIMESTAMP_LINE = re.compile(
    r"^\[\d{1,2}:\d{2}(?::\d{2})?\]\s*",
    re.MULTILINE,
)


def transcript_text_for_detection(transcript: str) -> str:
    """Plain text for content-type classifiers (strips live timestamp prefixes)."""
    if not transcript or not transcript.strip():
        return transcript
    lines: List[str] = []
    for line in transcript.splitlines():
        cleaned = _LIVE_TIMESTAMP_LINE.sub("", line).strip()
        if cleaned:
            lines.append(cleaned)
    if lines:
        return " ".join(lines)
    return transcript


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
    "casual_call": [
        {"id": "conversation_recap", "label": "Conversation Recap"},
        {"id": "topics_discussed",   "label": "Topics Discussed"},
        {"id": "plans_mentioned",    "label": "Plans Mentioned"},
        {"id": "highlights",         "label": "Highlights"},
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
    "music": [
        {"id": "song_meaning",     "label": "Song meaning"},
        {"id": "mood_vibe",        "label": "Mood & Vibe"},
        {"id": "song_structure",   "label": "Song structure"},
        {"id": "key_lines",        "label": "Key lines"},
    ],
}

# Types returned by detect_content_type (must match classifier prompt + generate._VALID_DETECTED_TYPES)
_DETECTABLE_CONTENT_TYPES = {
    "meeting", "podcast", "interview", "lecture", "tutorial", "blog", "news",
    "documentary", "sales_pitch", "client_discovery", "legal_financial", "coaching",
    "reaction", "sermon", "music", "casual_call", "generic",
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

        # Use first 800 words (strip live [MM:SS] lines so classifiers see prose)
        plain = transcript_text_for_detection(transcript)
        words = plain.split()
        excerpt = " ".join(words[:800]) if len(words) > 800 else plain

        prompt = f"""Read this transcript excerpt and classify it into exactly one of these categories:

  meeting          - team calls, standups, 1:1s, board meetings, work planning
  podcast          - interview shows, solo podcasts, hosted episodes, long-form conversation for an audience
  casual_call      - friends catching up, gaming calls, personal hangouts, informal Zoom with no work agenda
  interview        - job interviews, press interviews, profiles, Q&A with a guest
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
  music            - songs, music videos, sung lyrics, rap, vocal performances
  generic          - anything that does not clearly fit above (use casual_call for friend hangouts, not generic)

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

        detected_type = result.get("type", "generic")
        if detected_type not in _DETECTABLE_CONTENT_TYPES:
            detected_type = "generic"
        result["type"] = detected_type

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


def resolve_card_key(task_id: str) -> Dict[str, Optional[str]]:
    """Resolve how AI cards should be stored/looked up for a transcript.

    Returns:
        - {"cache_key": "video_id", "transcription_id": None} for URL-based (global cache)
        - {"cache_key": None, "transcription_id": "uuid"} for file/live (user-level)
    """
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        result = client.table("transcriptions").select("id, source_url, source_type").eq("task_id", task_id).execute()
        if result.data and len(result.data) > 0:
            row = result.data[0]
            source_url = row.get("source_url")
            source_type = row.get("source_type")

            # URL-based transcripts → use global cache_key (canonical video ID)
            if source_type == "url" and source_url:
                from app.services.transcription_service import extract_video_id
                canonical_id = extract_video_id(source_url)
                return {"cache_key": canonical_id, "transcription_id": None}

            # File/live transcripts → use user-level transcription_id
            return {"cache_key": None, "transcription_id": row["id"]}
    except Exception as e:
        logger.error(f"Failed to resolve card key for task {task_id}: {e}")
    # Fallback: treat as user-level with task_id
    return {"cache_key": None, "transcription_id": task_id}


def _build_card_query(table_query, card_key: Dict[str, Optional[str]], card_id: str):
    """Apply the correct filter (cache_key or transcription_id) to a Supabase query."""
    if card_key.get("cache_key"):
        return table_query.eq("cache_key", card_key["cache_key"]).eq("card_id", card_id)
    else:
        return table_query.eq("transcription_id", card_key["transcription_id"]).eq("card_id", card_id)


def _build_card_insert(card_key: Dict[str, Optional[str]], card_id: str, version: int,
                       content: str, content_type: str, card_label: str, user_id: str) -> dict:
    """Build the insert payload for a card, using either cache_key or transcription_id."""
    row = {
        "card_id": card_id,
        "version": version,
        "content": content,
        "content_type": content_type,
        "user_prompt": card_label,
        "user_id": user_id
    }
    if card_key.get("cache_key"):
        row["cache_key"] = card_key["cache_key"]
        # transcription_id is nullable — leave it out for global cards
    else:
        row["transcription_id"] = card_key["transcription_id"]
    return row


# Keep backward compatibility alias
def get_transcription_db_id(task_id: str) -> Optional[str]:
    """Legacy wrapper — returns transcription_id or task_id fallback."""
    key = resolve_card_key(task_id)
    return key.get("transcription_id") or task_id


def get_card_versions(task_id: str, card_id: str) -> List[Dict[str, Any]]:
    """Get all versions of a card."""
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        card_key = resolve_card_key(task_id)
        query = _build_card_query(
            client.table("generated_outputs").select("version, content"),
            card_key, card_id
        ).order("version", desc=False)
        
        if not card_key.get("cache_key"):
            query = query.gte("created_at", _seven_days_ago())
            
        result = query.execute()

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
        card_key = resolve_card_key(task_id)
        lookup_field = "cache_key" if card_key.get("cache_key") else "transcription_id"
        lookup_value = card_key.get("cache_key") or card_key.get("transcription_id")

        # Check if preference exists
        result = client.table("user_card_preferences") \
            .select("id") \
            .eq(lookup_field, lookup_value) \
            .eq("user_id", user_id) \
            .eq("card_id", card_id) \
            .execute()

        if result.data and len(result.data) > 0:
            client.table("user_card_preferences") \
                .update({"last_version": version, "updated_at": "now()"}) \
                .eq("id", result.data[0]["id"]) \
                .execute()
        else:
            pref_data = {
                "user_id": user_id,
                "card_id": card_id,
                "last_version": version
            }
            pref_data[lookup_field] = lookup_value
            client.table("user_card_preferences").insert(pref_data).execute()
        return True
    except Exception as e:
        logger.error(f"Failed to save user preference: {e}")
        return False


def get_user_card_preference(task_id: str, user_id: str, card_id: str) -> int:
    """Get the version a user was last viewing."""
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        card_key = resolve_card_key(task_id)
        lookup_field = "cache_key" if card_key.get("cache_key") else "transcription_id"
        lookup_value = card_key.get("cache_key") or card_key.get("transcription_id")

        result = client.table("user_card_preferences") \
            .select("last_version") \
            .eq(lookup_field, lookup_value) \
            .eq("user_id", user_id) \
            .eq("card_id", card_id) \
            .gte("updated_at", _seven_days_ago()) \
            .limit(1) \
            .execute()

        if result.data and len(result.data) > 0:
            return result.data[0].get("last_version", 0)
        return 0
    except Exception as e:
        logger.warning(f"Failed to fetch user preference for {card_id}: {e}")
        return 0

def mark_card_version_seen(task_id: str, user_id: str, card_id: str, version: int) -> None:
    """Record that a user has seen a specific card version."""
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        card_key = resolve_card_key(task_id)
        cache_key = card_key.get("cache_key")
        transcription_id = card_key.get("transcription_id")

        row = {
            "user_id": user_id,
            "card_id": card_id,
            "version": version,
        }
        if cache_key:
            row["cache_key"] = cache_key
        else:
            row["transcription_id"] = transcription_id

        client.table("user_card_seen_versions").upsert(
            row, on_conflict="user_id,card_id,version,cache_key"
        ).execute()
    except Exception as e:
        logger.warning(f"Failed to mark card version seen: {e}")


def get_unseen_card_versions(task_id: str, user_id: str, card_id: str) -> list:
    """Return all cached versions of a card the user has not seen in the last 90 days."""
    try:
        from app.services.supabase_client import get_supabase_client
        from datetime import datetime, timedelta, timezone
        client = get_supabase_client()
        card_key = resolve_card_key(task_id)
        cache_key = card_key.get("cache_key")
        transcription_id = card_key.get("transcription_id")

        # Fetch all cached versions
        query = _build_card_query(
            client.table("generated_outputs").select("version, content"),
            card_key, card_id
        ).order("version", desc=False)
        all_versions = query.execute().data or []

        if not all_versions:
            return []

        # Fetch versions seen by this user in last 90 days
        cutoff = (datetime.now(timezone.utc) - timedelta(days=90)).isoformat()
        seen_query = client.table("user_card_seen_versions") \
            .select("version") \
            .eq("user_id", user_id) \
            .eq("card_id", card_id) \
            .gte("seen_at", cutoff)

        if cache_key:
            seen_query = seen_query.eq("cache_key", cache_key)
        elif transcription_id:
            seen_query = seen_query.eq("transcription_id", str(transcription_id))

        seen_result = seen_query.execute()
        seen_versions = {row["version"] for row in (seen_result.data or [])}

        # Return only unseen versions
        return [v for v in all_versions if v["version"] not in seen_versions]

    except Exception as e:
        logger.warning(f"Failed to get unseen card versions: {e}")
        return []

def generate_card_new_version(
    task_id: str,
    card_id: str,
    card_label: str,
    content_type: str,
    transcript: str,
    user_id: str
) -> dict:
    """
    Check for unseen cached versions first.
    Only calls Ollama when all cached versions have been seen.
    New versions are added to the global pool.
    """
    import random

    # Check for unseen cached versions before calling Ollama
    unseen = get_unseen_card_versions(task_id, user_id, card_id)
    if unseen:
        chosen = random.choice(unseen)
        mark_card_version_seen(task_id, user_id, card_id, chosen["version"])
        logger.info(f"Serving unseen cached version {chosen['version']} for card {card_id} — no Ollama call")
        return {"version": chosen["version"], "content": chosen["content"]}

    # All versions seen — call Ollama to generate a fresh one
    logger.info(f"All versions seen for card {card_id} — calling Ollama")
    processor = OllamaProcessor()
    content = processor.generate_synthesis_card(card_id, card_label, content_type, transcript)

    try:
        client = get_supabase_client()
        card_key = resolve_card_key(task_id)

        # Get current max version
        query = _build_card_query(
            client.table("generated_outputs").select("version"),
            card_key, card_id
        ).order("version", desc=True).limit(1)
        result = query.execute()

        next_version = 1
        if result.data and len(result.data) > 0:
            next_version = result.data[0]["version"] + 1

        logger.info(f"Saving card {card_id} version {next_version} to generated_outputs")
        insert_data = _build_card_insert(card_key, card_id, next_version, content, content_type, card_label, user_id)
        client.table("generated_outputs").insert(insert_data).execute()

        mark_card_version_seen(task_id, user_id, card_id, next_version)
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
    1. Query existing versions (global cache_key or user transcription_id)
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
            card_key = resolve_card_key(task_id)
            logger.info(f"Saving card {card_id} version 1 to generated_outputs")
            insert_data = _build_card_insert(card_key, card_id, 1, content, content_type, card_label, user_id)
            client.table("generated_outputs").insert(insert_data).execute()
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


def detect_transcript_language(transcript: str) -> dict:
    """
    Detect the language of a transcript using qwen3.5.
    Uses first 200 words only for speed.
    Returns: {
        "language": "Spanish",
        "code": "es",
        "is_english": False,
        "confidence": 0.97
    }
    """
    import logging
    logger = logging.getLogger(__name__)

    words = transcript.split()
    excerpt = " ".join(words[:200])

    prompt = f"""Detect the language of this text. Respond ONLY with valid JSON.
No explanation, no markdown, no code blocks.

Text:
{excerpt}

Respond with exactly this JSON format:
{{"language": "English", "code": "en", "is_english": true, "confidence": 0.99}}

Rules:
- language: full language name in English (e.g. "Spanish", "French", "Tagalog")
- code: ISO 639-1 two-letter code (e.g. "es", "fr", "tl")
- is_english: true only if the text is primarily in English
- confidence: float between 0 and 1"""

    system = """You are a language detection expert.
You ONLY respond with valid JSON. No other text whatsoever.
Never include <think> tags or explanations."""

    try:
        from app.services.ollama_processor import OllamaProcessor
        processor = OllamaProcessor()
        result_text, _, _ = processor._generate_with_model(
            processor.SYNTHESIS_MODEL, prompt, system
        )

        # Strip think tags
        import re
        result_text = re.sub(
            r'<think>.*?</think>', '', result_text, flags=re.DOTALL
        ).strip()

        # Strip markdown fences
        result_text = result_text.strip('`').strip()
        if result_text.startswith('json'):
            result_text = result_text[4:].strip()

        import json
        data = json.loads(result_text)
        return {
            "language": data.get("language", "Unknown"),
            "code": data.get("code", "??"),
            "is_english": data.get("is_english", True),
            "confidence": float(data.get("confidence", 0.0)),
        }
    except Exception as e:
        logger.warning(f"Language detection failed: {e}")
        return {
            "language": "Unknown",
            "code": "??",
            "is_english": True,
            "confidence": 0.0,
        }


def translate_transcript_to_english(
    transcript: str,
    source_language: str,
) -> str:
    """
    Translate a full transcript to English using qwen3.5.
    Handles both JSON segment arrays and plain text transcripts.
    JSON mode: translates each segment individually to preserve timestamps.
    Text mode: sentence-aware chunking to avoid breaking mid-sentence.
    Raises ProcessingError on failure.
    """
    import json
    import logging
    import re
    from app.services.exceptions import ProcessingError
    from app.services.ollama_processor import OllamaProcessor

    logger = logging.getLogger(__name__)
    processor = OllamaProcessor()

    # ─────────────────────────────────────────────
    # Detect JSON segment format
    # ─────────────────────────────────────────────
    is_json = False
    segments = []

    try:
        parsed = json.loads(transcript)
        if isinstance(parsed, list) and parsed and "text" in parsed[0]:
            is_json = True
            segments = parsed
    except Exception:
        pass

    # ─────────────────────────────────────────────
    # System prompt (Raw text)
    # ─────────────────────────────────────────────
    text_system_prompt = f"""You are a professional translator.
Translate the following text from {source_language} to English.

Rules:
- Translate everything completely — do not skip, summarize, or omit anything
- Preserve the original paragraph structure and line breaks
- Remove any timestamps (e.g. [00:00], [01:23]) — do not include them in output
- Remove any speaker labels (e.g. "John:", "Speaker 1:") — do not include them in output
- Output only the clean translated text — no commentary, no notes, no explanations
- Write natural, fluent English — not word-for-word literal translation"""

    # ─────────────────────────────────────────────
    # System prompt (JSON Indexed Batch)
    # ─────────────────────────────────────────────
    json_system_prompt = f"""You are a professional translator.
Translate the following indexed segments from {source_language} to English.

Rules:
- Translate each segment completely
- Preserve the index format exactly: [0], [1], [2]...
- Each index must be on its own new line
- Remove any timestamps or speaker labels from the translated text
- Output only the translated indexed segments
- No commentary, no notes, no explanations"""

    # ─────────────────────────────────────────────
    # Post-processing layer (ONLY cleaning, no restructuring)
    # ─────────────────────────────────────────────
    def clean_translation(text: str) -> str:
        if not text:
            return text

        # 1. Remove model artifacts (e.g., <think> tags)
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)

        # 2. Normalize whitespace
        text = re.sub(r"\s+", " ", text).strip()

        # 3. Remove duplicated words
        text = re.sub(r"\b(\w+)( \1\b)+", r"\1", text, flags=re.IGNORECASE)

        return text

    # ─────────────────────────────────────────────
    # Core translation function
    # ─────────────────────────────────────────────
    def translate(text: str, sys_prompt: str = text_system_prompt) -> str:
        prompt = f"""INPUT:
\"\"\"
{text}
\"\"\"
"""

        result, _, _ = processor._generate_with_model(
            processor.SYNTHESIS_MODEL,
            prompt,
            sys_prompt,
            num_predict=16000,
            temperature=0.2
        )

        final_text = result if result else text
        return clean_translation(final_text)

    # ─────────────────────────────────────────────
    # JSON MODE (batched segment translation)
    # ─────────────────────────────────────────────
    if is_json:
        MAX_BATCH_CHARS = 4000

        # 1. Group segments into discrete batches
        batches = []
        current_batch = []
        batch_chars = 0

        for seg in segments:
            seg_len = len(seg.get("text", ""))
            if batch_chars + seg_len > MAX_BATCH_CHARS and current_batch:
                batches.append(current_batch)
                current_batch = []
                batch_chars = 0
            
            current_batch.append(seg)
            batch_chars += seg_len

        if current_batch:
            batches.append(current_batch)

        # 2. Translate each batch independently
        for batch in batches:
            # Build index-marked text using bracket tags
            batch_text = "\n".join(f'[{i}] {seg.get("text", "")}' for i, seg in enumerate(batch))

            if not batch_text.strip():
                continue

            translated = translate(batch_text, sys_prompt=json_system_prompt)

            # 3. Parse and filter result back to segments safely
            # Matches [0] Translated text, resilient to missing newlines
            matches = re.finditer(r'\[(\d+)\]\s*(.*?)(?=\s*\[\d+\]|\Z)', translated, flags=re.DOTALL)
            for match in matches:
                idx = int(match.group(1))
                if idx < len(batch):
                    batch[idx]["text"] = clean_translation(match.group(2))

        return json.dumps(segments)

    # ─────────────────────────────────────────────
    # TEXT MODE (sentence-aware chunking)
    # ─────────────────────────────────────────────
    text = transcript.strip()

    # Unicode-aware sentence splitting that works for ALL languages:
    # Splits on standard ASCII (.!?) plus Unicode full-width and
    # CJK/Arabic/Devanagari sentence-ending punctuation.
    sentences = re.split(
        r'(?<=[.!?\u3002\uff01\uff1f\u06d4\u0964])\s*',
        text
    )
    # Fallback: if splitting produced 0 or 1 giant sentence, force-split
    # on newlines or every MAX_CHARS characters so we never send a
    # >4000 char blob to the model.
    if len(sentences) <= 1 and len(text) > 4000:
        sentences = re.split(r'\n+', text)

    chunks = []
    buffer = ""
    MAX_CHARS = 4000

    for sentence in sentences:
        if not sentence.strip():
            continue
        if len(buffer) + len(sentence) < MAX_CHARS:
            buffer += " " + sentence
        else:
            if buffer.strip():
                chunks.append(buffer.strip())
            buffer = sentence

    if buffer.strip():
        chunks.append(buffer.strip())

    # Final fallback: if any chunk is still too large, hard-split it
    final_chunks = []
    for chunk in chunks:
        if len(chunk) <= MAX_CHARS:
            final_chunks.append(chunk)
        else:
            # Hard-split on word boundaries every MAX_CHARS characters
            words = chunk.split()
            sub_buffer = ""
            for word in words:
                if len(sub_buffer) + len(word) + 1 < MAX_CHARS:
                    sub_buffer += " " + word
                else:
                    if sub_buffer.strip():
                        final_chunks.append(sub_buffer.strip())
                    sub_buffer = word
            if sub_buffer.strip():
                final_chunks.append(sub_buffer.strip())

    chunks = [c for c in final_chunks if c.strip()]

    logger.info(f"Translation: {len(text)} chars split into {len(chunks)} chunk(s)")

    if len(chunks) == 1:
        # Single chunk — no threading overhead
        return translate(chunks[0], sys_prompt=text_system_prompt)

    # Multiple chunks — translate in parallel (capped at 4 workers)
    from concurrent.futures import ThreadPoolExecutor, as_completed, TimeoutError as FuturesTimeoutError

    CHUNK_TIMEOUT = 180  # 3 minutes max per chunk

    results = [None] * len(chunks)
    with ThreadPoolExecutor(max_workers=min(4, len(chunks))) as pool:
        future_to_index = {
            pool.submit(translate, chunk, text_system_prompt): i
            for i, chunk in enumerate(chunks)
        }
        for future in as_completed(future_to_index):
            i = future_to_index[future]
            try:
                results[i] = future.result(timeout=CHUNK_TIMEOUT)
                logger.info(f"Translation chunk {i+1}/{len(chunks)} complete")
            except FuturesTimeoutError:
                logger.warning(f"Translation chunk {i+1}/{len(chunks)} timed out after {CHUNK_TIMEOUT}s — using original text")
                results[i] = chunks[i]
            except Exception as e:
                logger.warning(f"Translation chunk {i+1}/{len(chunks)} failed: {e} — using original text")
                results[i] = chunks[i]

    return " ".join(r for r in results if r)


def get_cached_translation(transcription_id: str, canonical_video_id: str = None, user_id: str = None) -> str | None:
    """
    Check if a translation exists in the cache.
    Returns translated_text or None.
    """
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        
        if canonical_video_id:
            res = client.table("global_translation_cache").select("translated_text").eq("canonical_video_id", canonical_video_id).limit(1).execute()
            if res.data:
                return res.data[0]["translated_text"]

        if user_id:
            res = client.table("user_paid_translations") \
                .select("translated_text") \
                .eq("transcription_id", transcription_id) \
                .eq("user_id", user_id) \
                .gte("created_at", _seven_days_ago()) \
                .limit(1).execute()
            if res.data and res.data[0].get("translated_text"):
                return res.data[0]["translated_text"]

        return None
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(
            f"Cache check failed for {transcription_id}: {e}"
        )
        return None




# ─── Restore-state helpers ───────────────────────────────────────────────────

def get_all_card_states(task_id: str, user_id: str) -> Dict[str, Any]:
    """Batch-fetch all cached card versions + user preferences for a transcript.

    Returns a dict keyed by card_id:
        { "key_takeaways": { "versions": [...], "user_last_version": 2 }, ... }
    Only cards that the current user has previously interacted with
    (i.e. has a preference record for) are included. This prevents
    auto-populating another user's globally cached AI cards.
    """
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()

        key_info = resolve_card_key(task_id)
        cache_key = key_info.get("cache_key")
        transcription_id = key_info.get("transcription_id")

        # Fetch user preferences first — these gate which cards we restore.
        # Use the same lookup field that save_user_card_preference uses.
        if cache_key:
            prefs_result = client.table("user_card_preferences") \
                .select("card_id, last_version") \
                .eq("cache_key", cache_key) \
                .eq("user_id", user_id) \
                .gte("updated_at", _seven_days_ago()) \
                .execute()
        else:
            db_id = transcription_id or get_transcription_db_id(task_id)
            prefs_result = client.table("user_card_preferences") \
                .select("card_id, last_version") \
                .eq("transcription_id", db_id) \
                .eq("user_id", user_id) \
                .gte("updated_at", _seven_days_ago()) \
                .execute()

        # Build preference lookup
        pref_map: Dict[str, int] = {}
        if prefs_result.data:
            for p in prefs_result.data:
                pref_map[p["card_id"]] = p.get("last_version", 0)

        # If the user has no preferences at all, they haven't interacted
        # with any cards yet — return empty so cards stay collapsed.
        if not pref_map:
            return {}

        # Fetch generated outputs only for cards the user has interacted with
        if cache_key:
            versions_result = client.table("generated_outputs") \
                .select("card_id, version, content") \
                .eq("cache_key", cache_key) \
                .in_("card_id", list(pref_map.keys())) \
                .order("version", desc=False) \
                .execute()
        else:
            versions_result = client.table("generated_outputs") \
                .select("card_id, version, content") \
                .eq("transcription_id", transcription_id) \
                .in_("card_id", list(pref_map.keys())) \
                .order("version", desc=False) \
                .gte("created_at", _seven_days_ago()) \
                .execute()

        # Group versions by card_id (only cards in pref_map)
        cards: Dict[str, Any] = {}
        if versions_result.data:
            for row in versions_result.data:
                cid = row["card_id"]
                if cid not in cards:
                    cards[cid] = {"versions": [], "user_last_version": pref_map.get(cid, 0)}
                cards[cid]["versions"].append({
                    "version": row["version"],
                    "content": row["content"],
                })

        return cards
    except Exception as e:
        logger.warning(f"Failed to batch-fetch card states for task {task_id}: {e}")
        return {}


def has_user_paid_translation(user_id: str, transcription_id: str) -> bool:
    """Check if a user has already paid for translation on this transcript."""
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        result = client.table("user_paid_translations") \
            .select("id") \
            .eq("user_id", user_id) \
            .eq("transcription_id", transcription_id) \
            .gte("created_at", _seven_days_ago()) \
            .limit(1) \
            .execute()
        return bool(result.data)
    except Exception as e:
        logger.warning(f"Failed to check paid translation for user {user_id}: {e}")
        return False


def record_user_paid_translation(
    user_id: str, transcription_id: str, credits_charged: float,
    translated_text: str = None, source_language: str = None, source_language_code: str = None
) -> bool:
    """Record that a user has paid for translation on this transcript."""
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        
        data = {
            "user_id": user_id,
            "transcription_id": transcription_id,
            "credits_charged": credits_charged,
        }
        if translated_text is not None:
            data["translated_text"] = translated_text
            data["source_language"] = source_language
            data["source_language_code"] = source_language_code
            
        client.table("user_paid_translations").upsert(
            data, on_conflict="user_id,transcription_id"
        ).execute()
        return True
    except Exception as e:
        logger.warning(f"Failed to record paid translation for user {user_id}: {e}")
        return False


def get_translation_with_language(user_id: str, transcription_id: str) -> Dict[str, Any] | None:
    """Get cached translation text along with source language info.

    Returns:
        { "translated_text": "...", "source_language": "Japanese",
          "source_language_code": "ja" }
        or None if no translation exists.
    """
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        result = client.table("user_paid_translations") \
            .select("translated_text, source_language, source_language_code") \
            .eq("transcription_id", transcription_id) \
            .eq("user_id", user_id) \
            .gte("created_at", _seven_days_ago()) \
            .limit(1) \
            .execute()
        if result.data and result.data[0].get("translated_text"):
            return result.data[0]
        return None
    except Exception as e:
        logger.warning(f"Failed to fetch translation with language for {transcription_id}: {e}")
        return None

