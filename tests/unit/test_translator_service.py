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

def test_unknown_source_sends_an_undirected_prompt_and_strips_the_echo(monkeypatch):
    """No source language -> no "from X" clause, but still the light model.

    Also pins _clean_translation: the prompt template makes models echo a
    "Translation in <lang>:" preamble, which must never reach the UI.
    """
    calls = {}

    class FakeOP:
        def translate(self, text, language):
            calls["translate"] = (text, language)
            return ("SHOULD_NOT_RUN", 0, 0)

        def _generate_with_model(self, model, prompt, system, num_predict=256, temperature=0.2):
            calls["prompt"] = prompt
            return ("Translation in Spanish: HOLA", 0, 0)

    import app.services.ollama_processor as op_mod
    monkeypatch.setattr(op_mod, "OllamaProcessor", FakeOP, raising=False)

    out = ts._translate_sync("Hi", "Spanish")
    assert out == "HOLA"
    assert "translate" not in calls
    assert "from " not in calls["prompt"]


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
            return ("SHOULD_NOT_RUN", 0, 0)

        def _generate_with_model(self, model, prompt, system, num_predict=256, temperature=0.2):
            calls["prompt"] = prompt
            calls["system"] = system
            return ("Hola", 0, 0)

    import app.services.ollama_processor as op_mod
    monkeypatch.setattr(op_mod, "OllamaProcessor", FakeOP, raising=False)

    ts._translate_sync("Hi", "Spanish", source_language="auto")
    # 'auto' means unknown -> no directed clause anywhere in the prompt.
    assert "translate" not in calls
    assert "from auto" not in calls["prompt"].lower()
    assert "from auto" not in calls["system"].lower()


def test_all_languages_use_the_light_model_on_a_tight_budget(monkeypatch):
    """Japanese used to be routed to the heavy model; 2026-07-28 it is not.

    Measured on prod, gemma4:31b matched gpt-oss:120b's output on every
    previously "hard" language at 2-3.4x the speed, and on a LIVE translator
    that latency is the product. This also pins the two things that made the
    old fallback slow: never OllamaProcessor.translate() (heavy model,
    num_predict=4096, temperature=0.7) and always a tight deterministic budget.
    """
    from app.config import settings
    calls = {}

    class FakeOP:
        def translate(self, text, language):
            calls["translate"] = True
            return ("SHOULD_NOT_RUN", 0, 0)

        def _generate_with_model(self, model, prompt, system, num_predict=256, temperature=0.2):
            calls["model"] = model
            calls["num_predict"] = num_predict
            calls["temperature"] = temperature
            return ("こんにちは", 0, 0)

    import app.services.ollama_processor as op_mod
    monkeypatch.setattr(op_mod, "OllamaProcessor", FakeOP, raising=False)

    out = ts._translate_sync("Hello", "Japanese")
    assert out == "こんにちは"
    assert "translate" not in calls, "must not fall back to the heavy batch path"
    assert calls["model"] == settings.OLLAMA_INTERVIEW_MODEL
    assert calls["num_predict"] == 256
    assert calls["temperature"] == 0.2


def test_unknown_source_language_still_uses_the_light_model(monkeypatch):
    """The no-source-language branch used to call translate() — the heavy
    model at num_predict=4096. It must take the same light path as the rest."""
    from app.config import settings
    calls = {}

    class FakeOP:
        def translate(self, text, language):
            calls["translate"] = True
            return ("SHOULD_NOT_RUN", 0, 0)

        def _generate_with_model(self, model, prompt, system, num_predict=256, temperature=0.2):
            calls["model"] = model
            return ("hola", 0, 0)

    import app.services.ollama_processor as op_mod
    monkeypatch.setattr(op_mod, "OllamaProcessor", FakeOP, raising=False)

    assert ts._translate_sync("hello", "Spanish", source_language="") == "hola"
    assert "translate" not in calls
    assert calls["model"] == settings.OLLAMA_INTERVIEW_MODEL


def test_parser_recovers_translations_a_greedy_regex_threw_away():
    """Regression: r"\\{.*\\}" spanned to the LAST brace in the reply, so
    trailing prose or a second object produced invalid JSON and discarded a
    translation the model had already returned."""
    p = ts.parse_completeness_response
    assert p('{"complete": true, "translation": "Hello"}  Note: trails {off}') == (True, "Hello")
    assert p('{"complete": true, "translation": "Hello"}\n{"complete": false}') == (True, "Hello")
    assert p('```json\n{"complete": true, "translation": "Hello"}\n```') == (True, "Hello")
    # A brace inside the translation itself must still survive.
    assert p('{"complete": true, "translation": "He said {loudly} hi"}') == (True, "He said {loudly} hi")


def test_parser_salvages_a_translation_the_token_budget_cut_off():
    ok, tr = ts.parse_completeness_response(
        '{"complete":true,"translation":"I heard Qiqi and it keeps going on'
    )
    assert ok and tr.startswith("I heard Qiqi")
    # Too little to be worth showing -> still rejected.
    assert ts.parse_completeness_response('{"complete":true,"translation":"Hi') == (False, "")


def test_parser_still_rejects_genuinely_bad_output():
    p = ts.parse_completeness_response
    assert p('{"complete": false}') == (False, "")
    assert p('{"complete": true}') == (False, "")   # complete without a translation
    assert p("not json at all") == (False, "")
    assert p("") == (False, "")


def test_sentence_end_detection_across_scripts():
    e = ts._ends_complete_thought
    for done in ("Hello there.", "Where?", "Wait!", "好！", "我今天听到了琪琪。",
                 "مرحبا؟", "नमस्ते।", 'He said "hello."'):
        assert e(done), done
    for unfinished in ("So what I wanted", "我今天听到了", "", "   "):
        assert not e(unfinished), unfinished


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


# ── Ollama concurrency lanes (2026-07-28) ───────────────────────────────
#
# The live translator "stopped, then dumped a huge block": one process-global
# Semaphore(4) was shared by every Ollama call, so four Studio AI cards
# (num_predict up to 16000, TIMEOUT_SECONDS=600) could hold every slot for
# minutes while the translator's judge call blocked on an untimed acquire and
# segments piled up behind it. Live and batch now have separate lanes.

def test_live_and_batch_use_separate_ollama_lanes():
    from app.services.ollama_processor import (
        _ollama_lane, _ollama_semaphore, _ollama_live_semaphore,
    )
    # Every interactive budget in the codebase: coach 160, agent 200/400,
    # translator judge 512.
    for budget in (160, 200, 400, 512):
        assert _ollama_lane(budget) is _ollama_live_semaphore, budget
    # Every batch budget: Studio AI _generate 4096, synthesis 16000.
    for budget in (4096, 16000):
        assert _ollama_lane(budget) is _ollama_semaphore, budget


def test_batch_saturation_does_not_block_a_live_call():
    """The actual regression: fill the batch lane, a live call must still pass."""
    import threading
    import time as _t
    from app.services.ollama_processor import _ollama_lane, _ollama_semaphore

    held = _ollama_semaphore._value
    stop = threading.Event()
    entered = threading.Semaphore(0)

    def occupy():
        with _ollama_lane(16000):      # batch lane
            entered.release()
            stop.wait(timeout=5)

    threads = [threading.Thread(target=occupy, daemon=True) for _ in range(held)]
    for t in threads:
        t.start()
    for _ in range(held):              # wait until the batch lane is full
        assert entered.acquire(timeout=5)

    try:
        t0 = _t.time()
        acquired = _ollama_lane(512).acquire(timeout=2)
        waited = _t.time() - t0
        assert acquired, "live call could not acquire while batch lane was full"
        assert waited < 0.5, f"live call waited {waited:.2f}s behind batch work"
        _ollama_lane(512).release()
    finally:
        stop.set()
        for t in threads:
            t.join(timeout=5)


# ── don't translate speech that is already the target language (2026-07-29) ──

def test_target_language_speech_is_recognised_and_skipped():
    f = ts.is_already_target_language
    assert f("english", "English") is True
    assert f("English", "english") is True
    # Whisper's vocabulary vs ours.
    assert f("mandarin", "Chinese") is True
    assert f("castilian", "Spanish") is True
    assert f("filipino", "Tagalog") is True


def test_genuine_translation_work_is_never_skipped():
    f = ts.is_already_target_language
    assert f("chinese", "English") is False
    assert f("spanish", "English") is False
    # Conservative: an unknown/empty detection must translate, not skip.
    assert f("", "English") is False
    assert f("english", "") is False
    assert f(None, "English") is False


def test_script_overrules_a_wrong_language_detection():
    """Detection on a SHORT chunk is unreliable and a false 'english' silently
    drops a translation. Measured against a real Chinese video: 1 chunk in 15
    came back 'english' — the two-character utterance 結婚. Text full of CJK is
    not English no matter what the detector claims."""
    f = ts.is_already_target_language
    assert f("english", "English", "結婚") is False
    assert f("english", "English", "我都表演這麼大人物了") is False
    assert f("english", "English", "Привет") is False
    assert f("english", "English", "مرحبا") is False
    # A genuine English chunk still skips.
    assert f("english", "English", "This includes all of the bundles.") is True
    # No text supplied -> falls back to the language match alone.
    assert f("english", "English") is True
    # Non-Latin TARGET is unaffected by the guard (zh text in a ->Chinese session).
    assert f("chinese", "Chinese", "這個是臨時結婚協議書") is True


def test_same_script_pair_never_skips(monkeypatch):
    """Tagalog->English and Spanish->English are BOTH Latin, so a detection of
    'english' cannot be corroborated by script. Misdetected Tagalog would be
    deleted rather than translated, so these pairs never skip at all."""
    f = ts.is_already_target_language
    assert f("english", "English", "Kumusta ka na kaibigan", "Tagalog") is False
    assert f("english", "English", "Selamat pagi semua", "Indonesian") is False
    assert f("english", "English", "This is genuinely English", "Spanish") is False
    # Different scripts -> corroborated -> the optimisation still applies.
    assert f("english", "English", "This is genuinely English", "Chinese") is True
    assert f("english", "English", "This is genuinely English", "Japanese") is True
    # Unknown source falls back to the script test alone.
    assert f("english", "English", "This is genuinely English", "") is True
    assert f("english", "English", "結婚", "") is False
