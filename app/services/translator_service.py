"""Real-time translator for live transcription (Feature 1: Live Translator).

Parallel to coach_service.py, but with two deliberate differences:
  1. NO cooldown — every finalized segment is translated (you can't skip
     15 seconds of what the other person said in a meeting).
  2. No profile / knowledge base — translation is shaped only by the
     source + target language chosen at session start.

Design constraints (mirrors coach_service discipline):
  - Always runs as an asyncio task (fire-and-forget) from live.py's on_final
  - NEVER raises — all errors are logged and swallowed so a translation
    failure can never break the transcript stream
  - Runs the Ollama call in a thread (it is sync/blocking) so the event loop
    is not blocked
"""
import asyncio
import logging
import re
from typing import Optional

logger = logging.getLogger(__name__)

# Languages where the light/default model quality is weak enough that we route
# to the heavy model for a usable translation. Everything else uses the normal
# translate() path. Names are the English language names we pass to Ollama.
_HARD_LANGS = {
    "chinese", "mandarin", "japanese", "korean", "arabic", "hindi",
    "thai", "vietnamese", "hebrew", "russian", "farsi", "persian",
    "bengali", "tamil", "urdu",
}


def _clean_translation(raw: str, target_language: str) -> str:
    """Strip the prompt echo / preamble the model sometimes returns.

    The reused translate() prompt makes the model occasionally prepend the
    source text and a "Translation in <lang>:" line. We only want the actual
    translated text pushed to the UI.
    """
    if not raw:
        return ""
    text = raw.strip()

    # Drop everything up to and including a "Translation in <lang>:" marker
    # (with or without the language), which the prompt template can echo.
    marker = re.search(r"translation(?:\s+in\s+[A-Za-z ]+)?\s*:\s*", text, re.IGNORECASE)
    if marker:
        text = text[marker.end():].strip()

    # Some models wrap the answer in quotes or emphasis — strip a single layer.
    text = text.strip().strip('"').strip("*").strip()
    return text


def _translate_sync(text: str, target_language: str, source_language: str = "") -> str:
    """Blocking Ollama translate for a single short segment. Returns clean text.

    Uses the heavy model for hard languages, the standard translate() path
    otherwise. Naming the source language (when known) helps the model on
    ambiguous input. Never raises — returns "" on failure.
    """
    try:
        from app.services.ollama_processor import OllamaProcessor
        from app.config import settings

        op = OllamaProcessor()
        lang_key = (target_language or "").strip().lower()
        src = (source_language or "").strip()
        # "from X " clause only when we actually know the source language.
        from_clause = f"from {src} " if src and src.lower() != "auto" else ""

        if lang_key in _HARD_LANGS:
            # Heavy model, deterministic, short output — better quality on
            # distant/low-resource languages.
            prompt = (
                f"Translate the following text {from_clause}to {target_language}. "
                f"Output ONLY the translation, nothing else.\n\n{text}"
            )
            system = (
                f"You are a professional translator working on live speech fragments. "
                f"Translate accurately {from_clause}to {target_language}. Keep names and "
                f"numbers exactly as spoken. If the text is already entirely in "
                f"{target_language}, return it unchanged. Return only the translated text — "
                f"no preamble, no notes, no explanations."
            )
            result, _, _ = op._generate_with_model(
                settings.OLLAMA_MODEL, prompt, system,
                num_predict=256, temperature=0.2,
            )
        elif from_clause:
            # Light model but with an explicit source→target instruction.
            prompt = (
                f"Translate the following text {from_clause}to {target_language}. "
                f"Output ONLY the translation.\n\n{text}"
            )
            system = (
                f"You are a professional translator working on live speech fragments. "
                f"Translate {from_clause}to {target_language} accurately, keeping names and "
                f"numbers exactly as spoken. If the text is already entirely in "
                f"{target_language}, return it unchanged. Return only the translated text — "
                f"no preamble, no notes, no explanations."
            )
            result, _, _ = op._generate_with_model(
                settings.OLLAMA_INTERVIEW_MODEL, prompt, system,
                num_predict=256, temperature=0.2,
            )
        else:
            result, _, _ = op.translate(text, target_language)

        return _clean_translation(result, target_language)
    except Exception as e:  # noqa: BLE001 — must never propagate
        logger.warning(f"[TranslatorService] translate failed (swallowed): {e}")
        return ""


async def maybe_translate_segment(
    websocket,
    session_id: str,
    text: str,
    source_lang: str,
    target_lang: str,
    elapsed_seconds: float = 0.0,
) -> None:
    """Translate one finalized segment and push it to the browser.

    Fire-and-forget. NEVER raises. No cooldown — called on every final segment.
    """
    try:
        cleaned_source = (text or "").strip()
        if not cleaned_source:
            return
        if not target_lang:
            return

        # Run the blocking Ollama call off the event loop.
        translated = await asyncio.to_thread(_translate_sync, cleaned_source, target_lang, source_lang)
        if not translated:
            return

        payload = {
            "type": "translation",
            "source_text": cleaned_source,
            "translated_text": translated,
            "source_lang": source_lang or "auto",
            "target_lang": target_lang,
            "elapsed_seconds": elapsed_seconds,
        }
        try:
            await websocket.send_json(payload)
        except Exception as send_err:  # noqa: BLE001
            logger.warning(f"[TranslatorService] send failed (swallowed): {send_err}")
    except Exception as e:  # noqa: BLE001 — hard guarantee: never break the session
        logger.warning(f"[TranslatorService] maybe_translate_segment error (swallowed): {e}")
