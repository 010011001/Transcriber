"""Unit tests for the Live Translator service (Feature 1).

Verifies:
  - each finalized segment is translated (no cooldown/throttle)
  - the prompt-echo preamble is stripped from the model output
  - the `translation` envelope shape pushed to the websocket
  - hard languages route to the heavy model
  - the service NEVER raises (a translate failure can't break the session)
"""
import asyncio
import pytest

import app.services.translator_service as ts


class FakeWebSocket:
    def __init__(self):
        self.sent = []

    async def send_json(self, payload):
        self.sent.append(payload)


def _run(coro):
    return asyncio.run(coro)


# ── _clean_translation ──────────────────────────────────────────────

def test_clean_strips_translation_marker():
    raw = "Hello there\n\nTranslation in Spanish: Hola, ¿cómo estás?"
    assert ts._clean_translation(raw, "Spanish") == "Hola, ¿cómo estás?"


def test_clean_strips_marker_without_language():
    raw = "Translation: Bonjour"
    assert ts._clean_translation(raw, "French") == "Bonjour"


def test_clean_strips_wrapping_quotes():
    assert ts._clean_translation('"Hola"', "Spanish") == "Hola"


def test_clean_passthrough_when_no_marker():
    assert ts._clean_translation("Hola mundo", "Spanish") == "Hola mundo"


def test_clean_empty():
    assert ts._clean_translation("", "Spanish") == ""


# ── _translate_sync: model routing ──────────────────────────────────

def test_easy_language_uses_translate(monkeypatch):
    calls = {}

    class FakeOP:
        def translate(self, text, language):
            calls["translate"] = (text, language)
            return (f"Translation in {language}: HOLA", 0, 0)

        def _generate_with_model(self, *a, **k):
            calls["heavy"] = True
            return ("SHOULD_NOT_RUN", 0, 0)

    monkeypatch.setattr(ts, "OllamaProcessor", FakeOP, raising=False)
    # Patch the import inside the function by injecting into module namespace
    import app.services.ollama_processor as op_mod
    monkeypatch.setattr(op_mod, "OllamaProcessor", FakeOP, raising=False)

    out = ts._translate_sync("Hi", "Spanish")
    assert out == "HOLA"
    assert "heavy" not in calls
    assert calls["translate"] == ("Hi", "Spanish")


def test_easy_language_with_source_uses_directed_prompt(monkeypatch):
    """When a source language is known, even easy langs use a source→target
    prompt via the light model (not the bare translate())."""
    calls = {}

    class FakeOP:
        def translate(self, text, language):
            calls["translate"] = True
            return ("SHOULD_NOT_RUN", 0, 0)

        def _generate_with_model(self, model, prompt, system, num_predict=256, temperature=0.2):
            calls["prompt"] = prompt
            calls["system"] = system
            return ("Hola", 0, 0)

    import app.services.ollama_processor as op_mod
    monkeypatch.setattr(op_mod, "OllamaProcessor", FakeOP, raising=False)

    out = ts._translate_sync("Hello", "Spanish", source_language="English")
    assert out == "Hola"
    assert "translate" not in calls          # did NOT use the bare path
    assert "from English" in calls["prompt"]  # source named in the prompt
    assert "from English" in calls["system"]


def test_source_auto_is_ignored(monkeypatch):
    """source_language='auto' should NOT inject a 'from auto' clause."""
    calls = {}

    class FakeOP:
        def translate(self, text, language):
            calls["translate"] = (text, language)
            return ("Hola", 0, 0)

        def _generate_with_model(self, *a, **k):
            calls["heavy"] = True
            return ("X", 0, 0)

    import app.services.ollama_processor as op_mod
    monkeypatch.setattr(op_mod, "OllamaProcessor", FakeOP, raising=False)

    ts._translate_sync("Hi", "Spanish", source_language="auto")
    # 'auto' means unknown -> falls back to bare translate(), no directed prompt.
    assert calls.get("translate") == ("Hi", "Spanish")
    assert "heavy" not in calls


def test_hard_language_uses_heavy_model(monkeypatch):
    calls = {}

    class FakeOP:
        def translate(self, text, language):
            calls["translate"] = True
            return ("SHOULD_NOT_RUN", 0, 0)

        def _generate_with_model(self, model, prompt, system, num_predict=256, temperature=0.2):
            calls["heavy_model"] = model
            return ("こんにちは", 0, 0)

    import app.services.ollama_processor as op_mod
    monkeypatch.setattr(op_mod, "OllamaProcessor", FakeOP, raising=False)

    out = ts._translate_sync("Hello", "Japanese")
    assert out == "こんにちは"
    assert "translate" not in calls
    assert "heavy_model" in calls


def test_translate_sync_never_raises(monkeypatch):
    class BoomOP:
        def translate(self, *a, **k):
            raise RuntimeError("ollama down")

    import app.services.ollama_processor as op_mod
    monkeypatch.setattr(op_mod, "OllamaProcessor", BoomOP, raising=False)

    # Must swallow and return "" rather than raising.
    assert ts._translate_sync("Hi", "Spanish") == ""


# ── maybe_translate_segment: envelope + guards ─────────────────────

def test_pushes_translation_envelope(monkeypatch):
    monkeypatch.setattr(ts, "_translate_sync", lambda text, tgt, src="": "HOLA")
    ws = FakeWebSocket()
    _run(ts.maybe_translate_segment(ws, "sess1", "Hello", "English", "Spanish", elapsed_seconds=3.0))
    assert len(ws.sent) == 1
    env = ws.sent[0]
    assert env["type"] == "translation"
    assert env["source_text"] == "Hello"
    assert env["translated_text"] == "HOLA"
    assert env["source_lang"] == "English"
    assert env["target_lang"] == "Spanish"
    assert env["elapsed_seconds"] == 3.0


def test_empty_text_no_send(monkeypatch):
    monkeypatch.setattr(ts, "_translate_sync", lambda text, tgt, src="": "X")
    ws = FakeWebSocket()
    _run(ts.maybe_translate_segment(ws, "s", "   ", "English", "Spanish"))
    assert ws.sent == []


def test_missing_target_no_send(monkeypatch):
    monkeypatch.setattr(ts, "_translate_sync", lambda text, tgt, src="": "X")
    ws = FakeWebSocket()
    _run(ts.maybe_translate_segment(ws, "s", "Hello", "English", ""))
    assert ws.sent == []


def test_empty_translation_no_send(monkeypatch):
    monkeypatch.setattr(ts, "_translate_sync", lambda text, tgt, src="": "")
    ws = FakeWebSocket()
    _run(ts.maybe_translate_segment(ws, "s", "Hello", "English", "Spanish"))
    assert ws.sent == []


def test_no_cooldown_translates_every_segment(monkeypatch):
    """Unlike the coach (15s cooldown), consecutive segments all translate."""
    monkeypatch.setattr(ts, "_translate_sync", lambda text, tgt, src="": f"T:{text}")
    ws = FakeWebSocket()
    for seg in ["one", "two", "three"]:
        _run(ts.maybe_translate_segment(ws, "s", seg, "English", "Spanish"))
    assert [e["translated_text"] for e in ws.sent] == ["T:one", "T:two", "T:three"]


def test_send_failure_swallowed(monkeypatch):
    monkeypatch.setattr(ts, "_translate_sync", lambda text, tgt, src="": "HOLA")

    class BoomWS:
        async def send_json(self, payload):
            raise RuntimeError("socket closed")

    # Must not raise.
    _run(ts.maybe_translate_segment(BoomWS(), "s", "Hello", "English", "Spanish"))
