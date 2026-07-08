"""Unit tests for the shared translator STT routing (Live + TTS Translator).

One decision point in app/services/stt_routing.py drives BOTH live.py's
translator mode and tts_translator_ws.py — these tests pin the contract so
neither feature can silently drift.
"""
from app.services.stt_routing import (
    TRANSLATOR_AAI_LANGS,
    aai_speech_model_for,
    normalize_lang_code,
    use_whisper_for_translator,
)


def test_aai_lang_set_is_the_streaming_six():
    assert TRANSLATOR_AAI_LANGS == {"en", "es", "fr", "de", "it", "pt"}


def test_normalize_handles_region_case_and_none():
    assert normalize_lang_code("tl-PH") == "tl"
    assert normalize_lang_code(" EN ") == "en"
    assert normalize_lang_code("pt-BR") == "pt"
    assert normalize_lang_code(None) == ""
    assert normalize_lang_code("") == ""


def test_aai_langs_do_not_use_whisper():
    for code in ("en", "es", "fr", "de", "it", "pt", "EN", "pt-BR"):
        assert use_whisper_for_translator(code) is False


def test_other_langs_use_whisper():
    for code in ("tl", "zh", "ja", "sw", "la"):
        assert use_whisper_for_translator(code) is True


def test_unknown_or_auto_stays_on_whisper():
    # Whisper can auto-detect; AAI streaming cannot.
    assert use_whisper_for_translator("") is True
    assert use_whisper_for_translator(None) is True


def test_aai_model_override_multilingual_except_english():
    assert aai_speech_model_for("en") is None  # .env default (english model)
    for code in ("es", "fr", "de", "it", "pt"):
        assert aai_speech_model_for(code) == "universal-streaming-multilingual"
    # Whisper-routed languages never get an AAI model.
    assert aai_speech_model_for("tl") is None
