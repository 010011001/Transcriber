"""Unit tests for the chunked-Whisper Live Translator STT (Feature 1 lang fix).

Covers the buffer/flush logic + WAV wrapping + Whisper call with a forced
language, and the never-raises guarantee.
"""
import time
import wave

import pytest

import app.services.live_translator_stt as lts
from app.services.live_translator_stt import LiveTranslatorSTT, _BYTES_PER_SEC


def _pcm(seconds: float) -> bytes:
    return b"\x00\x00" * int(seconds * lts.SAMPLE_RATE)


def test_chunk_bytes_sizing():
    b = LiveTranslatorSTT(chunk_seconds=4.0)
    assert b._chunk_bytes == 4 * _BYTES_PER_SEC  # 128000


def test_should_flush_when_full():
    b = LiveTranslatorSTT(chunk_seconds=2.0)
    assert not b.should_flush()
    b.add_audio(_pcm(2.0))
    assert b.should_flush()


def test_should_flush_on_idle_with_partial_buffer(monkeypatch):
    b = LiveTranslatorSTT(chunk_seconds=4.0)
    b.add_audio(_pcm(1.0))  # above MIN, below chunk
    # Not idle yet.
    assert not b.should_flush()
    # Simulate the idle gap by backdating last_add.
    b._last_add = time.time() - (lts.IDLE_FLUSH_SECONDS + 0.1)
    assert b.should_flush()


def test_no_flush_below_min():
    b = LiveTranslatorSTT()
    b.add_audio(_pcm(0.3))  # below MIN_FLUSH_SECONDS
    b._last_add = time.time() - 10  # even after idle
    assert not b.should_flush()
    assert b.flush() == ""  # too little to transcribe


def test_flush_wraps_wav_and_calls_whisper_with_language(monkeypatch):
    captured = {}

    class FakeWhisper:
        def transcribe_audio(self, path, skip_lyrics_retry=False, language=None):
            captured["path"] = path
            captured["language"] = language
            captured["skip"] = skip_lyrics_retry
            # Verify the temp file is a real, readable 16k mono 16-bit WAV.
            with wave.open(path, "rb") as wf:
                captured["rate"] = wf.getframerate()
                captured["channels"] = wf.getnchannels()
                captured["width"] = wf.getsampwidth()
            return [{"text": "Kumusta"}, {"text": "ka?"}]

    monkeypatch.setattr(
        lts, "GroqWhisperService", lambda: FakeWhisper(), raising=False
    )
    # Patch the import site inside _transcribe.
    import app.services.groq_whisper as gw
    monkeypatch.setattr(gw, "GroqWhisperService", lambda: FakeWhisper(), raising=False)

    b = LiveTranslatorSTT(language_code="tl", chunk_seconds=1.0)
    b.add_audio(_pcm(1.0))
    text = b.flush()

    assert text == "Kumusta ka?"
    assert captured["language"] == "tl"
    assert captured["skip"] is True
    assert captured["rate"] == 16000
    assert captured["channels"] == 1
    assert captured["width"] == 2


def test_flush_clears_buffer(monkeypatch):
    import app.services.groq_whisper as gw

    class FakeWhisper:
        def transcribe_audio(self, path, skip_lyrics_retry=False, language=None):
            return [{"text": "hi"}]

    monkeypatch.setattr(gw, "GroqWhisperService", lambda: FakeWhisper(), raising=False)
    b = LiveTranslatorSTT(chunk_seconds=1.0)
    b.add_audio(_pcm(1.0))
    assert b.has_pending()
    b.flush()
    assert not b.has_pending()  # buffer emptied


def test_flush_never_raises(monkeypatch):
    import app.services.groq_whisper as gw

    class BoomWhisper:
        def transcribe_audio(self, *a, **k):
            raise RuntimeError("groq down")

    monkeypatch.setattr(gw, "GroqWhisperService", lambda: BoomWhisper(), raising=False)
    b = LiveTranslatorSTT(chunk_seconds=1.0)
    b.add_audio(_pcm(1.0))
    # Must swallow and return "" — a transcription failure can't break the session.
    assert b.flush() == ""


def test_auto_detect_when_no_language(monkeypatch):
    captured = {}
    import app.services.groq_whisper as gw

    class FakeWhisper:
        def transcribe_audio(self, path, skip_lyrics_retry=False, language=None):
            captured["language"] = language
            return [{"text": "x"}]

    monkeypatch.setattr(gw, "GroqWhisperService", lambda: FakeWhisper(), raising=False)
    b = LiveTranslatorSTT(language_code="", chunk_seconds=1.0)  # empty -> None
    b.add_audio(_pcm(1.0))
    b.flush()
    assert captured["language"] is None


def test_flush_retains_overlap_tail(monkeypatch):
    """With overlap_seconds set, flush keeps the chunk tail so the next chunk
    re-includes it (words at the boundary aren't clipped)."""
    b = LiveTranslatorSTT(chunk_seconds=1.0, overlap_seconds=0.09)
    transcribed = {}
    monkeypatch.setattr(b, "_transcribe", lambda pcm: transcribed.update(n=len(pcm)) or "ok")

    b.add_audio(_pcm(1.0))
    assert b.flush() == "ok"
    expected_tail = (int(0.09 * 32000) // 2) * 2  # sample-aligned bytes
    assert len(b._buf) == expected_tail            # tail retained
    assert transcribed["n"] == 32000               # full chunk was transcribed

    # The retained tail alone must NOT re-flush (it's below MIN_FLUSH_SECONDS).
    assert b.has_pending() is False
    assert b.flush() == ""


def test_no_overlap_by_default(monkeypatch):
    b = LiveTranslatorSTT(chunk_seconds=1.0)
    monkeypatch.setattr(b, "_transcribe", lambda pcm: "ok")
    b.add_audio(_pcm(1.0))
    b.flush()
    assert len(b._buf) == 0
