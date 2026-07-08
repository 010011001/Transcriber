"""Shared STT engine routing for translator features (Live + TTS Translator).

ONE decision point for "which STT engine handles this source language":
AssemblyAI Universal-Streaming Multilingual supports exactly six languages
with true sub-second streaming; everything else (incl. Tagalog) uses the
chunked Groq Whisper path (`LiveTranslatorSTT`, ~99 languages, VAD-endpointed).

Used by BOTH app/routes/live.py (Live Translator mode) and
app/routes/tts_translator_ws.py (TTS Translator live preview) — do not
duplicate this set/decision inline in route handlers, or the two features
will drift out of sync.
"""
from typing import Optional

# Languages AssemblyAI Universal-Streaming Multilingual can stream.
TRANSLATOR_AAI_LANGS = {"en", "es", "fr", "de", "it", "pt"}

# The multilingual streaming model (the .env default is the English-only one).
AAI_MULTILINGUAL_MODEL = "universal-streaming-multilingual"


def normalize_lang_code(source_lang_code: Optional[str]) -> str:
    """'tl-PH' -> 'tl', ' EN ' -> 'en', None -> ''."""
    return (source_lang_code or "").strip().lower().split("-")[0]


def use_whisper_for_translator(source_lang_code: Optional[str]) -> bool:
    """True when the source language needs the Groq Whisper fallback.

    Unknown/auto source language also stays on Whisper (it can auto-detect;
    AAI streaming cannot).
    """
    return normalize_lang_code(source_lang_code) not in TRANSLATOR_AAI_LANGS


def aai_speech_model_for(source_lang_code: Optional[str]) -> Optional[str]:
    """AssemblyAI speech model override for an AAI-routed translator session.

    Non-English AAI languages need the multilingual model (the configured
    default is universal-streaming-english); English uses the default (None).
    """
    lang = normalize_lang_code(source_lang_code)
    if lang in TRANSLATOR_AAI_LANGS and lang != "en":
        return AAI_MULTILINGUAL_MODEL
    return None
