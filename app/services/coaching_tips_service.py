"""Daily-refreshed coaching technique tips.

Two responsibilities, deliberately split by call path:
  - get_tips()  — fast Redis read used by the LIVE coach path. Never raises,
                  never touches the DB or network. Returns [] on any miss.
  - refresh_all() — the SLOW daily Celery-beat job. Transcribes curated public
                  URLs via Groq Whisper and distills them with the heavy Ollama
                  model into short technique tips.

Tips are STYLE guidance only — they shape how the assistant phrases answers,
never the facts it states (facts come only from the user's profile). Source
content is PUBLIC URLs only; this never reads any user's transcripts.
"""
import json
import logging
import os
import re
from pathlib import Path

from app.config import settings
from app.services.redis_service import get_redis_client
from app.services.ollama_processor import OllamaProcessor

logger = logging.getLogger(__name__)

VALID_CATEGORIES = ("interview", "sales", "discovery")
TIPS_KEY = "coaching:tips:{category}"

MAX_TIPS = 10
_MAX_TRANSCRIPT_CHARS = 16000   # cap distill input to keep the heavy call bounded
_MIN_TRANSCRIPT_CHARS = 40

_SOURCES_PATH = os.path.join(os.path.dirname(__file__), "..", "config", "coaching_sources.json")

_DISTILL_SYSTEM = (
    "You are a communication coach. From the transcript of coaching content, "
    "extract the most useful, concrete TECHNIQUE tips for how to PHRASE and "
    "STRUCTURE spoken answers — framing, wording, handling objections, moving a "
    "conversation forward. Output ONLY a numbered list of short imperative tips "
    "(max 12 words each). No preamble, no facts about any company or person, no "
    "explanations — just the techniques."
)

# Matches "1. tip", "1) tip", "- tip", "* tip"
_LINE_RE = re.compile(r"^\s*(?:\d+[.)]|[-*])\s+(.*\S)\s*$")


# ── Live path: fast Redis read (never raises) ───────────────────────


def get_tips(category: str) -> list:
    """Return cached technique tips for a category (live path).

    Fast, read-only, never raises. Returns [] on miss/error/invalid category
    so the live prompt degrades to exactly its pre-feature behavior.
    """
    if category not in VALID_CATEGORIES:
        return []
    try:
        raw = get_redis_client().get(TIPS_KEY.format(category=category))
        if not raw:
            return []
        s = raw.decode() if isinstance(raw, bytes) else raw
        data = json.loads(s)
        if isinstance(data, list):
            return [str(x) for x in data if str(x).strip()]
        return []
    except Exception as e:
        logger.warning(f"[CoachingTips] get_tips failed (returning []): {e}")
        return []


# ── Config + storage helpers ────────────────────────────────────────


def _load_sources() -> dict:
    """Load and validate the curated source URLs. Returns {} on any error."""
    try:
        with open(os.path.abspath(_SOURCES_PATH), "r", encoding="utf-8") as f:
            data = json.load(f)
        out = {}
        for cat in VALID_CATEGORIES:
            urls = data.get(cat) or []
            out[cat] = [u for u in urls if isinstance(u, str) and u.strip()]
        return out
    except Exception as e:
        logger.error(f"[CoachingTips] failed to load sources: {e}")
        return {}


def _store_tips(category: str, tips: list) -> None:
    """Cache tips for a category. Skips empty lists so a failed refresh
    never wipes the previous good tips."""
    if category not in VALID_CATEGORIES or not tips:
        return
    try:
        get_redis_client().set(TIPS_KEY.format(category=category), json.dumps(tips))
    except Exception as e:
        logger.warning(f"[CoachingTips] _store_tips failed: {e}")


# ── Distill (one heavy Ollama call) ─────────────────────────────────


def _distill(category: str, transcript_text: str) -> list:
    """One heavy-Ollama call: transcript -> short technique tips. [] on failure."""
    text = (transcript_text or "").strip()
    if len(text) < _MIN_TRANSCRIPT_CHARS:
        return []
    text = text[:_MAX_TRANSCRIPT_CHARS]
    try:
        proc = OllamaProcessor()
        user = f"Coaching content category: {category}\n\nTranscript:\n{text}\n\nList the technique tips."
        raw, _, _ = proc._generate_with_model(
            settings.OLLAMA_MODEL, user, system=_DISTILL_SYSTEM,
            num_predict=400, temperature=0.4,
        )
    except Exception as e:
        logger.warning(f"[CoachingTips] distill failed for {category}: {e}")
        return []

    tips = []
    for line in (raw or "").splitlines():
        m = _LINE_RE.match(line)
        if m:
            tip = m.group(1).strip().strip("\"'*`").strip()
            if tip:
                tips.append(tip)
    return tips[:MAX_TIPS]


# ── Daily refresh pipeline (slow; Celery beat) ──────────────────────


def _transcribe_url(url: str) -> str:
    """Download + Whisper-transcribe one public URL to plain text. '' on failure."""
    # Imported lazily so the live path (get_tips) never pulls these heavy deps.
    from app.services.downloader import Downloader
    from app.services.groq_whisper import GroqWhisperService

    audio_path = None
    try:
        downloader = Downloader(settings.UPLOAD_DIR)
        audio_path, _title = downloader.download_audio_from_url(url)
    except Exception as e:
        logger.warning(f"[CoachingTips] download failed for {url}: {e}")
        return ""
    try:
        whisper = GroqWhisperService()
        segments = whisper.transcribe_audio(audio_path, skip_lyrics_retry=True)
        return " ".join(s.get("text", "") for s in segments).strip()
    except Exception as e:
        logger.warning(f"[CoachingTips] transcribe failed for {url}: {e}")
        return ""
    finally:
        if audio_path:
            try:
                Path(audio_path).unlink(missing_ok=True)
            except Exception:
                pass


def refresh_category(category: str) -> list:
    """Transcribe + distill all URLs for one category, store, return tips."""
    sources = _load_sources().get(category, [])
    if not sources:
        return []
    parts = []
    for url in sources:
        text = _transcribe_url(url)
        if text:
            parts.append(text)
    combined = "\n\n".join(parts)
    tips = _distill(category, combined)
    _store_tips(category, tips)  # skips empty -> keeps previous good tips
    logger.info(
        f"[CoachingTips] refreshed {category}: {len(tips)} tips "
        f"from {len(parts)}/{len(sources)} urls"
    )
    return tips


def refresh_all() -> dict:
    """Refresh every category. Returns {category: tip_count}."""
    out = {}
    for cat in VALID_CATEGORIES:
        try:
            out[cat] = len(refresh_category(cat))
        except Exception as e:
            logger.error(f"[CoachingTips] refresh_category({cat}) crashed: {e}")
            out[cat] = 0
    return out
