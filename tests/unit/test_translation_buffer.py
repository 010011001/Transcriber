"""Unit tests for the completeness-aware translation buffer (Live Translator).

Covers: multi-fragment accumulation into ONE translation, immediate
translation of complete short utterances, the FORCED timeout fallback,
buffer clearing after both outcomes, session-end finalize, and the
fail-safe on malformed model JSON.
"""
import asyncio

import app.services.translator_service as ts
from app.services.translator_service import (
    TranslationAccumulator,
    parse_completeness_response,
)


def run(coro):
    return asyncio.run(coro)


class FakeWS:
    def __init__(self):
        self.sent = []

    async def send_json(self, payload):
        self.sent.append(payload)


class ScriptedJudge:
    """Replaces _judge_and_translate_sync with scripted (complete, translation)
    responses; records every (text, mode) call."""

    def __init__(self, script):
        self.script = list(script)
        self.calls = []

    def __call__(self, text, target_language, source_language, mode):
        self.calls.append({"text": text, "mode": mode})
        return self.script.pop(0) if self.script else (False, "")


def _accum(ws, judge, monkeypatch, timeout=0.05, **kw):
    monkeypatch.setattr(ts, "_judge_and_translate_sync", judge)
    return TranslationAccumulator(
        websocket=ws, session_id="s1",
        source_lang="Tagalog", target_lang="English",
        timeout_seconds=timeout, **kw,
    )


# ── accumulation ─────────────────────────────────────────────────────────

def test_fragments_accumulate_into_one_translation(monkeypatch):
    """Two VAD fragments of one sentence -> ONE translation of the whole
    thought, not two fragment translations."""
    ws = FakeWS()
    judge = ScriptedJudge([(False, ""), (True, "I am going to the market")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch)
        b.append("Pupunta ako", 1.0)
        await b.process()
        assert ws.sent == []          # incomplete: nothing shown yet
        b.append("sa palengke", 2.0)
        await b.process()
        b._cancel_timer()
        return b

    b = run(scenario())
    assert len(ws.sent) == 1
    assert ws.sent[0]["source_text"] == "Pupunta ako sa palengke"
    assert ws.sent[0]["translated_text"] == "I am going to the market"
    assert ws.sent[0]["type"] == "translation"
    assert judge.calls[0] == {"text": "Pupunta ako", "mode": "NORMAL"}
    assert judge.calls[1] == {"text": "Pupunta ako sa palengke", "mode": "NORMAL"}
    assert b._parts == []             # buffer cleared after normal outcome


def test_complete_short_utterance_translates_immediately(monkeypatch):
    """A standalone short utterance must NOT wait for more input.

    Mode is FORCED, not NORMAL: "Saan?" ends in terminal punctuation, so since
    2026-07-28 the buffer stops paying a round trip to ask a question it can
    already answer. The user-visible outcome is unchanged — one call, one
    immediate translation — and FORCED is the mode that always delivers.
    """
    ws = FakeWS()
    judge = ScriptedJudge([(True, "Where?")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch)
        b.append("Saan?", 3.0)
        await b.process()
        return b

    b = run(scenario())
    assert [p["translated_text"] for p in ws.sent] == ["Where?"]
    assert ws.sent[0]["elapsed_seconds"] == 3.0
    assert judge.calls == [{"text": "Saan?", "mode": "FORCED"}]
    assert b._parts == []


def test_unpunctuated_fragment_still_asks_the_judge(monkeypatch):
    """The punctuation shortcut must not swallow the buffering behaviour:
    text that does NOT end a sentence still goes out as NORMAL so the model
    can say 'keep buffering'."""
    ws = FakeWS()
    judge = ScriptedJudge([(False, "")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch)
        b.append("Gusto kong bumili ng", 1.0)
        await b.process()
        return b

    b = run(scenario())
    assert judge.calls == [{"text": "Gusto kong bumili ng", "mode": "NORMAL"}]
    assert ws.sent == []              # nothing shown yet
    assert b._parts == ["Gusto kong bumili ng"]   # still buffered


# ── timeout fallback ─────────────────────────────────────────────────────

def test_timeout_forces_translation_of_stuck_buffer(monkeypatch):
    """Model keeps saying 'incomplete' and the speaker goes quiet: the
    timeout fires a FORCED translation and clears the buffer."""
    ws = FakeWS()
    judge = ScriptedJudge([(False, ""), (True, "We just")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch, timeout=0.05)
        b.append("Kami lang", 1.0)
        await b.process()
        assert ws.sent == []
        await asyncio.sleep(0.2)      # let the timeout worker fire
        return b

    b = run(scenario())
    assert [c["mode"] for c in judge.calls] == ["NORMAL", "FORCED"]
    assert [p["translated_text"] for p in ws.sent] == ["We just"]
    assert b._parts == []             # cleared after forced outcome


def test_new_segment_cancels_pending_timeout(monkeypatch):
    """A new fragment arriving before the timeout must supersede it — no
    premature forced translation of a thought still in progress."""
    ws = FakeWS()
    judge = ScriptedJudge([(False, ""), (True, "full sentence")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch, timeout=0.2)
        b.append("Gusto kong", 1.0)
        await b.process()
        await asyncio.sleep(0.05)     # timeout armed but not yet fired
        b.append("bumili ng isda", 2.0)
        await b.process()             # cancels the timer, judges complete
        await asyncio.sleep(0.3)      # old timer must NOT fire afterwards
        return b

    run(scenario())
    assert [c["mode"] for c in judge.calls] == ["NORMAL", "NORMAL"]
    assert len(ws.sent) == 1
    assert ws.sent[0]["source_text"] == "Gusto kong bumili ng isda"


def test_finalize_force_flushes_remaining_buffer(monkeypatch):
    """Session teardown: whatever is still buffered gets a FORCED translation
    so the user's final words aren't lost."""
    ws = FakeWS()
    judge = ScriptedJudge([(False, ""), (True, "final words")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch, timeout=60.0)
        b.append("huling salita", 9.0)
        await b.process()
        await b.finalize()
        return b

    b = run(scenario())
    assert [c["mode"] for c in judge.calls] == ["NORMAL", "FORCED"]
    assert [p["translated_text"] for p in ws.sent] == ["final words"]
    assert b._parts == []
    assert run(_noop(b)) is None  # finalize twice is harmless


async def _noop(b):
    await b.finalize()


# ── anti-starvation under continuous speech ──────────────────────────────
# With a playing video there is never 4s of quiet, so the timeout alone can
# NEVER fire — repeated "incomplete" verdicts or a fat buffer must escalate.

def test_incomplete_streak_forces_translation(monkeypatch):
    ws = FakeWS()
    judge = ScriptedJudge([(False, ""), (False, ""), (True, "forced out")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch, timeout=60.0, max_incomplete=2)
        for frag in ("isa", "dalawa", "tatlo"):
            b.append(frag, 1.0)
            await b.process()
        b._cancel_timer()
        return b

    b = run(scenario())
    assert [c["mode"] for c in judge.calls] == ["NORMAL", "NORMAL", "FORCED"]
    assert [p["translated_text"] for p in ws.sent] == ["forced out"]
    assert ws.sent[0]["source_text"] == "isa dalawa tatlo"
    assert b._parts == []
    assert b._incomplete_streak == 0


def test_word_cap_forces_translation(monkeypatch):
    ws = FakeWS()
    judge = ScriptedJudge([(True, "long out")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch, timeout=60.0, max_words=5)
        b.append("isa dalawa tatlo apat lima anim", 1.0)  # 6 words >= cap
        await b.process()
        b._cancel_timer()
        return b

    run(scenario())
    assert judge.calls[0]["mode"] == "FORCED"
    assert [p["translated_text"] for p in ws.sent] == ["long out"]


# ── fail-safe on malformed model output ──────────────────────────────────

def test_malformed_response_treated_as_incomplete(monkeypatch):
    """A judge failure (malformed JSON path returns (False, '')) shows
    NOTHING to the user — buffer kept for the timeout to resolve."""
    ws = FakeWS()
    judge = ScriptedJudge([(False, "")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch, timeout=60.0)
        b.append("kahit ano", 1.0)
        await b.process()
        b._cancel_timer()
        return b

    b = run(scenario())
    assert ws.sent == []
    assert b._parts == ["kahit ano"]  # nothing lost, nothing garbled shown


def test_parse_valid_complete():
    assert parse_completeness_response(
        '{"complete": true, "translation": "Where?"}'
    ) == (True, "Where?")


def test_parse_wrapped_in_fences_and_prose():
    raw = 'Sure! ```json\n{"complete": true, "translation": "Hello there"}\n```'
    assert parse_completeness_response(raw) == (True, "Hello there")


def test_parse_incomplete_verdict():
    assert parse_completeness_response('{"complete": false}') == (False, "")


def test_parse_malformed_inputs_fail_safe():
    for raw in ("", None, "garbage", '{"complete": true}',  # missing translation
                '{"complete": true, "translation": ""}',
                '{"complete": tru', "[1,2,3]"):
        assert parse_completeness_response(raw) == (False, "")


def test_forced_mode_falls_back_to_plain_translate_on_garbage(monkeypatch):
    """FORCED must always deliver: unparseable model output falls back to the
    legacy plain translation instead of withholding the final words."""
    class FakeOP:
        def _generate_with_model(self, model, prompt, system, **kw):
            return "not json at all", 0, 0

    import app.services.ollama_processor as opmod
    monkeypatch.setattr(opmod, "OllamaProcessor", FakeOP)
    monkeypatch.setattr(ts, "_translate_sync", lambda t, tgt, src: "fallback text")

    assert ts._judge_and_translate_sync("Kami lang", "English", "Tagalog", "FORCED") \
        == (True, "fallback text")
    # NORMAL mode with the same garbage: fail-safe "not complete yet".
    assert ts._judge_and_translate_sync("Kami lang", "English", "Tagalog", "NORMAL") \
        == (False, "")


def test_generate_with_model_honors_model_argument():
    """Regression: _generate_with_model used to silently ignore its model arg
    and always call self.MODEL (the heavy default) — which routed the
    translator judge to a reasoning model that burned the whole num_predict
    budget on thinking and returned empty text."""
    from app.services.ollama_processor import OllamaProcessor

    captured = {}

    class FakeClient:
        def generate(self, model, prompt, system=None, options=None):
            captured["model"] = model
            return {"response": "ok", "prompt_eval_count": 1, "eval_count": 1}

    class FakePool:
        def get_client(self, max_wait=0):
            return FakeClient()

    op = object.__new__(OllamaProcessor)  # skip __init__ (needs real keys)
    op._pool = FakePool()

    holder = [None]
    op._generate_impl("hi", "sys", {}, holder, model="light-model-x")
    assert captured["model"] == "light-model-x"
    assert holder[0][0] == "ok"

    # No model given -> falls back to the class default.
    op._generate_impl("hi", "sys", {}, holder)
    assert captured["model"] == OllamaProcessor.MODEL


# ── mid-sentence cuts must not be translated alone (2026-07-28) ──────────
#
# The STT's latency cap slices continuous speech mid-sentence. Translating that
# half on its own put ONE spoken sentence into the panel as TWO entries —
# observed in a scored run as "…la revisión trimestral." followed by a lone
# "llamada." (the translated tail of "quarterly review call.").

def test_mid_sentence_chunk_waits_for_its_continuation(monkeypatch):
    ws = FakeWS()
    judge = ScriptedJudge([(True, "SHOULD NOT BE CALLED")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch)
        b.append("Thank you for joining the quarterly review", 1.0, mid_sentence=True)
        await b.process()
        return b

    b = run(scenario())
    assert judge.calls == [], "a mid-sentence cut must not reach the judge"
    assert ws.sent == [], "nothing should be shown yet"
    assert b._parts == ["Thank you for joining the quarterly review"]


def test_continuation_completes_the_sentence_as_one_entry(monkeypatch):
    ws = FakeWS()
    judge = ScriptedJudge([(True, "Gracias por unirse a la llamada de revisión trimestral.")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch)
        b.append("Thank you for joining the quarterly review", 1.0, mid_sentence=True)
        await b.process()                      # buffered, no judge call
        b.append("call.", 2.0, mid_sentence=False)   # pause-cut continuation
        await b.process()
        return b

    b = run(scenario())
    # ONE judged call, carrying the whole sentence.
    assert len(judge.calls) == 1
    assert judge.calls[0]["text"] == "Thank you for joining the quarterly review call."
    # ONE panel entry, not two.
    assert [p["translated_text"] for p in ws.sent] == [
        "Gracias por unirse a la llamada de revisión trimestral."
    ]
    assert b._parts == []


def test_starvation_cap_still_overrides_a_mid_sentence_tail(monkeypatch):
    """Uninterrupted speech must not buffer forever just because every chunk
    is a mid-sentence cut — the word cap still forces a flush."""
    ws = FakeWS()
    judge = ScriptedJudge([(True, "traducido")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch)
        b._max_words = 5
        b.append("one two three four five six", 1.0, mid_sentence=True)
        await b.process()
        return b

    run(scenario())
    assert len(judge.calls) == 1, "word cap must override the mid-sentence hold"
    assert judge.calls[0]["mode"] == "FORCED"
    assert [p["translated_text"] for p in ws.sent] == ["traducido"]


def test_punctuation_only_translation_is_not_shown(monkeypatch):
    """A chunk that reduces to punctuation must never reach the panel — seen
    live as a lone '.' entry."""
    ws = FakeWS()
    judge = ScriptedJudge([(True, ".")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch)
        b.append("call.", 1.0)
        await b.process()

    run(scenario())
    assert ws.sent == [], "punctuation-only translation should be suppressed"


# ── forced flush must not silently swallow speech (2026-07-29) ───────────
#
# _flush_forced clears the buffer BEFORE translating and used to send only
# `if translation:`. An empty forced translation therefore discarded the user's
# words with no output and no log. Reproduced live on a Chinese session: 3 of
# 12 transcribed lines never reached the panel, every one of them a line the
# judge had answered "incomplete" (which parks text on exactly this path).

def test_forced_flush_retries_before_giving_up(monkeypatch):
    """Judge path returns nothing -> fall back to the plain translator rather
    than dropping speech that is already out of the buffer."""
    ws = FakeWS()
    judge = ScriptedJudge([(True, "")])          # forced call yields nothing
    calls = []

    def fake_translate(text, target, source=""):
        calls.append(text)
        return "rescued translation"

    monkeypatch.setattr(ts, "_translate_sync", fake_translate)

    async def scenario():
        b = _accum(ws, judge, monkeypatch, timeout=60.0)
        b.append("十萬就十萬 但是", 1.0)
        await b._flush_forced()
        return b

    b = run(scenario())
    assert calls == ["十萬就十萬 但是"], "must retry on the plain translator"
    assert [p["translated_text"] for p in ws.sent] == ["rescued translation"]
    assert b._parts == []


def test_forced_flush_logs_when_speech_is_really_lost(monkeypatch, caplog):
    """If BOTH attempts fail the words are gone — but it must be visible."""
    import logging
    ws = FakeWS()
    judge = ScriptedJudge([(True, "")])
    monkeypatch.setattr(ts, "_translate_sync", lambda text, target, source="": "")

    async def scenario():
        b = _accum(ws, judge, monkeypatch, timeout=60.0)
        b.append("這個是臨時結婚協議書", 1.0)
        with caplog.at_level(logging.WARNING):
            await b._flush_forced()
        return b

    b = run(scenario())
    assert ws.sent == []
    assert b._parts == []
    assert any("no translation" in r.message and "這個是臨時結婚協議書" in r.message
               for r in caplog.records), "a dropped sentence must be logged"


def test_forced_flush_survives_being_cancelled_mid_translation(monkeypatch):
    """THE vanishing-sentence bug.

    process() cancels the pending timer on every new segment. _flush_forced
    clears the buffer BEFORE translating, so a cancel landing between the clear
    and the send destroyed the speech — the translation had already succeeded.
    The flush is shielded now: it must still deliver.
    """
    ws = FakeWS()
    started = asyncio.Event()

    def slow_judge(text, target, source, mode):
        return (True, f"translated::{text}")

    async def scenario():
        monkeypatch.setattr(ts, "_judge_and_translate_sync", slow_judge)
        b = TranslationAccumulator(
            websocket=ws, session_id="s1", source_lang="Chinese",
            target_lang="English", timeout_seconds=0.05,
        )
        b.append("這個是臨時結婚協議書", 1.0)
        b._arm_timer()
        await asyncio.sleep(0.12)        # let the worker wake and start flushing
        b._cancel_timer()                 # exactly what the next segment does
        await asyncio.sleep(0.4)          # give the shielded flush time to land
        return b

    b = run(scenario())
    assert [p["source_text"] for p in ws.sent] == ["這個是臨時結婚協議書"], (
        "a cancel must not discard a translation the flush already produced"
    )
    assert b._parts == []


def test_cancel_while_still_sleeping_flushes_nothing(monkeypatch):
    """The normal case must be unchanged: superseded before any work started,
    so the text stays buffered for the segment that superseded it."""
    ws = FakeWS()
    judge = ScriptedJudge([(True, "should not run")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch, timeout=5.0)
        b.append("十萬就十萬 但是", 1.0)
        b._arm_timer()
        await asyncio.sleep(0.05)         # still sleeping
        b._cancel_timer()
        await asyncio.sleep(0.1)
        return b

    b = run(scenario())
    assert ws.sent == [], "nothing should have been flushed"
    assert b._parts == ["十萬就十萬 但是"], "text must remain buffered"


# ── finished sentences must not wait for an unfinished one (2026-07-29) ───
#
# The buffer was judged as ONE unit. A 6s STT chunk gets cut mid-sentence, so
# the buffer reads "[3 finished sentences] + [half a sentence]" and the judge
# correctly answered "not complete" — so NOTHING was shown, the incomplete
# streak climbed, and a starvation cap eventually dumped the whole backlog at
# once. Reported twice from live use as "stops, then goes lump sum".

def test_finished_sentences_go_out_without_waiting_for_the_fragment(monkeypatch):
    ws = FakeWS()
    judge = ScriptedJudge([(True, "They settled it.")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch, timeout=60.0)
        # One chunk: two finished sentences plus a half-spoken third.
        b.append("Nag-arreglo naman sila. Wala pa noon dati. Pinagkamalan po ng",
                 1.0, mid_sentence=True)
        await b.process()
        b._cancel_timer()
        return b

    b = run(scenario())
    # Judged ONLY the finished part, and as FORCED — punctuation already
    # proves completeness, so no verdict is needed on it.
    assert len(judge.calls) == 1
    assert judge.calls[0]["text"] == "Nag-arreglo naman sila. Wala pa noon dati."
    assert judge.calls[0]["mode"] == "FORCED"
    # Shown immediately rather than held for the cap.
    assert [p["translated_text"] for p in ws.sent] == ["They settled it."]
    # Only the genuine fragment stays behind.
    assert b._parts == ["Pinagkamalan po ng"]


def test_a_lone_fragment_still_waits(monkeypatch):
    """No terminal punctuation anywhere -> nothing is finished, so the old
    judge path must still handle it rather than emitting half a sentence."""
    ws = FakeWS()
    judge = ScriptedJudge([(False, "")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch, timeout=60.0)
        b.append("Kasi ako habang lady guard nagsasideline po ako", 1.0)
        await b.process()
        b._cancel_timer()
        return b

    b = run(scenario())
    assert ws.sent == []
    assert b._parts == ["Kasi ako habang lady guard nagsasideline po ako"]


def test_unspaced_script_splits_on_its_own_terminators(monkeypatch):
    """CJK has no word spaces and uses 。！？ — the split must follow that."""
    ws = FakeWS()
    judge = ScriptedJudge([(True, "This is the agreement. Six months.")])

    async def scenario():
        b = _accum(ws, judge, monkeypatch, timeout=60.0)
        b.append("這個是臨時結婚協議書。為期半年。簽了以後 表面上我們是", 1.0,
                 mid_sentence=True)
        await b.process()
        b._cancel_timer()
        return b

    b = run(scenario())
    assert judge.calls[0]["text"] == "這個是臨時結婚協議書。為期半年。"
    assert b._parts == ["簽了以後 表面上我們是"]
    assert len(ws.sent) == 1
