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
    text_system_prompt = f"""You are a professional translation engine.

TASK:
Translate the following {source_language} text into natural, fluent English.

STRICT RULES:
- Output ONLY the translated text
- Do NOT add any labels, structure, or formatting
- Do NOT infer roles (no “Q:”, “A:”, “Interviewer”, “Speaker”, etc.)
- Do NOT summarize or shorten the content
- Do NOT expand or add explanations
- Preserve meaning exactly as spoken/written
- Keep natural flow of speech if it is conversational
- If text is repetitive, preserve repetition unless it is clearly broken or corrupted
- Do not add headings, bullet points, or commentary
- If the input contains dialogue or interview format, translate it as plain text only. Do not label speakers or format it as a conversation.
- No <think> tags

IMPORTANT:
This is raw transcription. Treat it as continuous text unless explicit structure is already present."""

    # ─────────────────────────────────────────────
    # System prompt (JSON Indexed Batch)
    # ─────────────────────────────────────────────
    json_system_prompt = f"""You are a highly accurate professional translator.

TASK:
Translate the following {source_language} text into natural, fluent English.

STRICT RULES:
- The input is formatted with XML tags: <line id="0">text</line>
- You MUST return exactly the same XML structure
- Translate the text inside the tags separately
- Do NOT merge, split, or reorder the <line> tags
- Do NOT add any labels, structure, or formatting beyond the <line> tags
- Do NOT infer roles (no “Q:”, “A:”, etc.)
- Do NOT expand or add explanations
- No <think> tags"""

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
            num_predict=min(8192, 4096 + len(text)),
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
            # Build index-marked text using XML tags
            batch_text = "\n".join(f'<line id="{i}">{seg.get("text", "")}</line>' for i, seg in enumerate(batch))

            if not batch_text.strip():
                continue

            translated = translate(batch_text, sys_prompt=json_system_prompt)

            # 3. Parse and filter result back to segments safely
            matches = re.finditer(r'<line id="(\d+)">(.*?)</line>', translated, flags=re.DOTALL)
            for match in matches:
                idx = int(match.group(1))
                if idx < len(batch):
                    batch[idx]["text"] = clean_translation(match.group(2))

        return json.dumps(segments)

    # ─────────────────────────────────────────────
    # TEXT MODE (sentence-aware chunking)
    # ─────────────────────────────────────────────
    text = transcript.strip()

    sentences = re.split(r'(?<=[.!?])\s+', text)

    chunks = []
    buffer = ""
    MAX_CHARS = 1200

    for sentence in sentences:
        if len(buffer) + len(sentence) < MAX_CHARS:
            buffer += " " + sentence
        else:
            chunks.append(buffer.strip())
            buffer = sentence

    if buffer:
            chunks.append(buffer.strip())

    translated_chunks = []
    for chunk in chunks:
        if not chunk.strip():
            continue
        translated_chunks.append(translate(chunk, sys_prompt=text_system_prompt))

    return " ".join(translated_chunks)


def get_cached_translation(transcription_id: str) -> str | None:
    """
    Check if a translation exists in the cache.
    Returns translated_text or None.
    """
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        result = client.table("transcript_translations").select(
            "translated_text"
        ).eq("transcription_id", transcription_id).limit(1).execute()

        if result.data:
            return result.data[0]["translated_text"]
        return None
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(
            f"Cache check failed for {transcription_id}: {e}"
        )
        return None


def save_translation_cache(
    transcription_id: str,
    source_language: str,
    source_language_code: str,
    translated_text: str,
) -> None:
    """Save translation to global cache."""
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        client.table("transcript_translations").upsert({
            "transcription_id": transcription_id,
            "source_language": source_language,
            "source_language_code": source_language_code,
            "translated_text": translated_text,
        }, on_conflict="transcription_id").execute()
    except Exception as e:
        import logging
        logging.getLogger(__name__).warning(
            f"Failed to save translation cache: {e}"
        )

