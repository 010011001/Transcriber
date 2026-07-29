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
import json
import logging
import os
import re
from typing import List, Optional, Tuple

logger = logging.getLogger(__name__)

# ── Completeness-aware buffering (Whisper translator path only) ─────────
# VAD chunking flushes transcripts on ~500ms pauses — including mid-sentence
# pauses — so raw segments are often fragments ("Saan tayo") that translate
# badly in isolation. The accumulator below buffers segments and lets the
# model itself judge, in the SAME call that translates, whether the buffer is
# a complete thought yet. If the speaker trails off, a timeout (independent
# from and much longer than the VAD pause threshold) forces a best-effort
# translation of whatever accumulated.
TRANSLATOR_BUFFER_TIMEOUT_SECONDS = float(os.getenv("TRANSLATOR_BUFFER_TIMEOUT_SECONDS", "4.0"))
# Anti-starvation caps: with CONTINUOUS speech (e.g. a playing video) the
# quiet-timeout above never fires — each new segment cancels it. So the buffer
# is force-translated once the model has said "incomplete" this many times in
# a row, or once it holds this many words, whichever comes first. Guarantees
# the translation panel always progresses no matter what the judge says.
#
# 2026-07-28: MAX_WORDS 60 -> 25. 60 words is roughly 25 SECONDS of speech —
# far too long to be a safety net for a live translator. Reported from live
# use as the translator "stopping, then suddenly translating a huge chunk"
# that had already fallen behind the conversation. 25 words (~10s) still
# absorbs a judge that keeps answering "incomplete", without letting the panel
# drift that far from what is being said.
#
# NOTE this cap is only the LAST resort. In normal use the buffer flushes on
# whichever comes first: sentence-final punctuation (_ends_complete_thought —
# the per-sentence behaviour), the judge returning "complete", the 4s quiet
# timeout, or 2 consecutive "incomplete" verdicts. If you are hitting the word
# cap regularly, something upstream is wrong — the most likely culprit is
# Ollama lane starvation (see _ollama_lane in ollama_processor.py), which
# stalls the judge call itself and lets segments pile up behind it.
TRANSLATOR_BUFFER_MAX_INCOMPLETE = int(os.getenv("TRANSLATOR_BUFFER_MAX_INCOMPLETE", "2"))
TRANSLATOR_BUFFER_MAX_WORDS = int(os.getenv("TRANSLATOR_BUFFER_MAX_WORDS", "25"))

# Languages that USED to be routed to the heavy model (OLLAMA_MODEL) because
# the light model then in use — ministral-3:8b — translated them poorly.
#
# 2026-07-28: that routing is retired. The light model is now gemma4:31b (~4x
# the parameters of the 8B it replaced), and measured head-to-head on prod it
# matches the heavy model's output on every one of these languages while being
# 2-3.4x faster — which is the whole ballgame for a LIVE translator:
#
#   language   gpt-oss:120b (was)   gemma4:31b (now)   quality
#   Chinese          3.0s                0.9s          equivalent
#   Japanese         2.1s                0.9s          equivalent
#   Korean           2.2s                0.8s          equivalent
#   Arabic           2.7s                0.8s          equivalent
#   Russian          1.6s                0.8s          equivalent
#
# The set is kept only to document what changed and to make a revert obvious;
# nothing reads it any more. To go back, route these to settings.OLLAMA_MODEL
# in _translate_sync and _judge_and_translate_sync.
_RETIRED_HEAVY_ROUTED_LANGS = frozenset({
    "chinese", "mandarin", "japanese", "korean", "arabic", "hindi",
    "thai", "vietnamese", "hebrew", "russian", "farsi", "persian",
    "bengali", "tamil", "urdu",
})


# Sentence-final punctuation across the scripts we translate: Latin, CJK,
# Arabic/Urdu, Devanagari. Used to skip asking a question we can already answer.
_SENTENCE_END = ("." , "!", "?", "。", "！", "？", "…", "؟", "۔", "।", "॥")

# Any letter or digit in ANY script — used to reject a "translation" that is
# nothing but punctuation before it reaches the panel.
_HAS_CONTENT_RE = re.compile(r"[^\W_]", re.UNICODE)


# Whisper reports a language NAME ("english", "chinese"); the translator is
# configured with an English language name too, so they compare directly. These
# are the cases where the two vocabularies disagree on the same language.
_LANG_ALIASES = {
    "mandarin": "chinese", "cantonese": "chinese", "yue": "chinese",
    "castilian": "spanish", "flemish": "dutch", "farsi": "persian",
    "filipino": "tagalog", "brazilian portuguese": "portuguese",
    "moldavian": "romanian", "bosnian": "serbian",
}


def _canon_language(name: str) -> str:
    n = (name or "").strip().lower()
    return _LANG_ALIASES.get(n, n)


# Letters that simply cannot be part of a Latin-script language. Used to
# overrule a language detection that the text itself contradicts.
_NON_LATIN_SCRIPT = re.compile(
    "["
    "぀-ヿ"   # kana
    "㐀-䶿一-鿿豈-﫿"   # CJK
    "가-힯"   # Hangul
    "Ѐ-ӿ"   # Cyrillic
    "؀-ۿ"   # Arabic
    "֐-׿"   # Hebrew
    "ऀ-ॿ"   # Devanagari
    "฀-๿"   # Thai
    "က-႟"   # Myanmar
    "]"
)
_LATIN_SCRIPT_LANGUAGES = frozenset({
    "english", "spanish", "french", "german", "italian", "portuguese", "dutch",
    "polish", "romanian", "turkish", "indonesian", "malay", "tagalog",
    "vietnamese", "swahili", "czech", "danish", "swedish", "norwegian",
    "finnish", "hungarian", "catalan", "croatian", "slovak", "slovenian",
    "estonian", "latvian", "lithuanian", "welsh", "icelandic", "albanian",
    "afrikaans",
})


def is_already_target_language(
    detected_language: str, target_language: str, text: str = "",
    source_language: str = "",
) -> bool:
    """True when the speech Whisper heard is ALREADY the target language.

    A Chinese→English session is a statement about intent, not a promise about
    what will be said: people demo things, quote things, code-switch, or simply
    pick the wrong source. When the speaker talks English in a →English session
    there is nothing to translate, and sending it through anyway produced a
    panel entry whose "translation" was a byte-for-byte copy of its source —
    one wasted LLM call per line, and visual noise beside every one.

    ⚠️ `text` is not optional in spirit: language detection on a SHORT chunk is
    unreliable, and a false "english" here silently drops a translation. Scored
    against a real Chinese video, 1 chunk in 15 came back as "english" — the
    two-character utterance 結婚 — which would have been skipped and never
    translated. So a detection that the script contradicts is overruled: text
    containing CJK/Cyrillic/Arabic/etc. is not English no matter what the
    detector says.

    ⚠️ The script check only works when the two languages USE different scripts.
    Chinese→English can be corroborated (Chinese text is visibly not English);
    Tagalog→English cannot — both are Latin, so "Kumusta ka na kaibigan"
    misdetected as English looks exactly like English to any script test and
    would be skipped and lost. A same-script pair therefore never skips: we act
    only on a detection we can independently verify.

    That costs the optimisation for pairs like Spanish→English (someone
    speaking English there still gets a redundant identical entry), which is
    the right trade. The two failure directions are not equal — wrongly skipping
    DELETES a sentence the user needed; wrongly translating merely repeats one
    they can already read.

    Conservative throughout: unknown detection, empty target, a script mismatch,
    or an unverifiable same-script pair all return False, and False means
    "translate it". Only a confident, corroborated match skips.
    """
    d = _canon_language(detected_language)
    t = _canon_language(target_language)
    if not d or not t or d != t:
        return False
    if t in _LATIN_SCRIPT_LANGUAGES and _NON_LATIN_SCRIPT.search(text or ""):
        return False
    s = _canon_language(source_language)
    if s and (s in _LATIN_SCRIPT_LANGUAGES) == (t in _LATIN_SCRIPT_LANGUAGES):
        # Same script family — nothing to corroborate the detection against.
        return False
    return True


def _split_finished_sentences(text: str) -> Tuple[str, str]:
    """Split a buffer into (sentences that are FINISHED, trailing fragment).

    This is what makes the translation panel keep pace with the speaker. The
    buffer used to be judged as ONE unit: a 6s STT chunk gets cut mid-sentence,
    so the buffer reads "[3 finished sentences] + [half a sentence]", and the
    judge — correctly — answered "not complete". Nothing was shown at all, the
    incomplete streak climbed, and when a starvation cap finally fired the whole
    backlog arrived as one block. Reported twice from live use as the translator
    "stopping, then going lump sum".

    Splitting lets the finished part go out NOW (we can see it ends in terminal
    punctuation — no need to ask a model) while only the genuine fragment waits
    for its continuation.

    Returns ("", text) when nothing is finished yet, so callers fall through to
    the existing judge path unchanged.
    """
    t = (text or "").strip()
    if not t:
        return "", ""
    # Reuse the STT's splitter: it knows CJK/Thai/Burmese terminators (。！？ ။
    # ។ …) which need no trailing space, and won't split "3.14".
    from app.services.live_translator_stt import _split_sentences, _is_unspaced

    char_mode = _is_unspaced(t)
    sents = [s for s in _split_sentences(t, char_mode) if s.strip()]
    if not sents:
        return "", t
    joiner = "" if char_mode else " "
    if _ends_complete_thought(t):
        return joiner.join(sents).strip(), ""
    if len(sents) < 2:
        return "", t          # one unfinished fragment — nothing to send yet
    return joiner.join(sents[:-1]).strip(), sents[-1].strip()


def _ends_complete_thought(text: str) -> bool:
    """True if the buffer visibly ends a sentence.

    The judge call answers two questions at once — "is this complete?" and
    "what is the translation?" — but when the text already ends in terminal
    punctuation the first answer is free. Prod logs showed long runs of
    '{"complete": false}' replies, each one a full 1.3-6s round trip that
    rendered NOTHING for the user before the buffer finally timed out. Anything
    ending a sentence now goes straight to a FORCED (always-delivers) call, so
    a finished sentence costs one round trip instead of two or more.
    """
    t = (text or "").rstrip().rstrip('"\'”’)]')
    return bool(t) and t.endswith(_SENTENCE_END)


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

    Always the light model on a tight, deterministic budget — this is a live
    path and it is only ever handed one short segment.

    The generic OllamaProcessor.translate() is deliberately NOT used any more:
    it routes through _generate(), which is the heavy model at num_predict=4096
    and temperature 0.7 — a batch-summarisation profile that has no business on
    a latency-critical live segment. Naming the source language (when known)
    helps the model on ambiguous input. Never raises — returns "" on failure.
    """
    try:
        from app.services.ollama_processor import OllamaProcessor
        from app.config import settings

        op = OllamaProcessor()
        src = (source_language or "").strip()
        # "from X " clause only when we actually know the source language.
        from_clause = f"from {src} " if src and src.lower() != "auto" else ""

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


# ── Completeness-judgment + translation combined prompt ─────────────────
# One Ollama call both judges whether the accumulated transcript is a complete
# thought AND translates it — never two round-trips per phrase. Output is a
# strict JSON contract; anything unparseable is treated as "not complete yet"
# (fail-safe: never show broken output, let the timeout force a result later).

_COMPLETENESS_SYSTEM = (
    "You are a professional simultaneous interpreter translating live "
    "{source_language} speech into {target_language}. Transcript text arrives "
    "in fragments; a fragment may be an incomplete thought. You judge "
    "completeness and translate in a single response, always as strict JSON."
)

_COMPLETENESS_PROMPT = """MODE: {mode}

Below is accumulated live transcript text in {source_language}. Decide whether it is a COMPLETE thought — a full sentence, a full question, or a short utterance that stands on its own (e.g. an exclamation or one-word question).

Respond with ONLY a JSON object on one line, no other text:
- Complete thought: {{"complete": true, "translation": "<the {target_language} translation>"}}
- Not yet complete (MODE NORMAL only): {{"complete": false}}

If MODE is FORCED, the speaker has stopped talking: ALWAYS treat the text as complete and translate it best-effort, even if it is a fragment.

Rules: keep names and numbers exactly as spoken. If the text is already entirely in {target_language}, use it unchanged as the translation. Never add notes or explanations.

Examples (Tagalog → English shown; apply the same judgment to {source_language}):
Text: "Saan tayo" -> {{"complete": false}}
Text: "Saan?" -> {{"complete": true, "translation": "Where?"}}
Text: "Pupunta ako sa palengke bukas." -> {{"complete": true, "translation": "I am going to the market tomorrow."}}
Text: "Gusto kong bumili ng" -> {{"complete": false}}
Text: "Gusto kong bumili ng isda" -> {{"complete": true, "translation": "I want to buy fish"}}

Text ({source_language}):
{text}

JSON:"""

# Salvage path for a reply the token budget cut off mid-translation: the model
# already did the work, so recovering it beats showing the user nothing.
_TRUNCATED_TRANSLATION_RE = re.compile(
    r'"complete"\s*:\s*true.*?"translation"\s*:\s*"(.+)', re.DOTALL
)
_MIN_SALVAGE_CHARS = 20


def parse_completeness_response(raw: str) -> Tuple[bool, str]:
    """Parse the model's JSON verdict. Returns (complete, translation).

    Fail-safe: a malformed response -> (False, "") — treated as "not complete
    yet" so garbled output is never shown to the user.

    This used to search with a GREEDY r"\\{.*\\}", which spans from the first
    brace to the LAST one in the reply. Any trailing prose containing a brace,
    or a second JSON object, therefore produced invalid JSON and threw away a
    translation the model had already returned — visible in prod as
    "incomplete/unparseable (raw 908 chars)" right after a valid
    '{"complete":true,...' opening. raw_decode stops at the end of the FIRST
    complete object instead, so trailing junk can no longer corrupt the parse.
    """
    text = raw or ""
    start = text.find("{")
    if start == -1:
        return False, ""

    try:
        obj, _ = json.JSONDecoder().raw_decode(text[start:])
        if isinstance(obj, dict) and obj.get("complete"):
            translation = str(obj.get("translation") or "").strip()
            if translation:
                return True, translation
        # Valid JSON that says "not complete" (or omits the translation).
        return False, ""
    except ValueError:
        pass  # not a complete JSON object — try to salvage a truncated one

    match = _TRUNCATED_TRANSLATION_RE.search(text[start:])
    if match:
        salvaged = match.group(1)
        # Drop a dangling escape, then undo the JSON string escaping by hand —
        # the object never closed, so json.loads can't do it for us.
        salvaged = salvaged.rstrip("\\").replace('\\"', '"').replace("\\n", " ")
        salvaged = salvaged.rstrip('"').strip()
        if len(salvaged) >= _MIN_SALVAGE_CHARS:
            logger.info(
                f"[TranslatorService] salvaged truncated translation "
                f"({len(salvaged)} chars) from a {len(text)}-char reply"
            )
            return True, salvaged
    return False, ""


def _judge_and_translate_sync(
    text: str, target_language: str, source_language: str, mode: str
) -> Tuple[bool, str]:
    """Blocking single Ollama call: completeness judgment + translation.

    Returns (complete, translation). NORMAL mode: (False, "") means "keep
    buffering". FORCED mode never returns (False, ""): on a malformed verdict
    it falls back to the plain legacy translation so the user still gets a
    best-effort result. Never raises.
    """
    forced = (mode or "").upper() == "FORCED"
    try:
        from app.services.ollama_processor import OllamaProcessor
        from app.config import settings

        op = OllamaProcessor()
        src_name = (source_language or "").strip() or "the source language"
        # One model for every language pair now — see the note on
        # _RETIRED_HEAVY_ROUTED_LANGS. The heavy model cost 1.6-3.0s per call
        # against gemma4's 0.8-0.9s for output of the same quality, and on a
        # live translator that latency IS the product.
        model = settings.OLLAMA_INTERVIEW_MODEL

        system = _COMPLETENESS_SYSTEM.format(
            source_language=src_name, target_language=target_language
        )
        prompt = _COMPLETENESS_PROMPT.format(
            mode="FORCED" if forced else "NORMAL",
            source_language=src_name,
            target_language=target_language,
            text=text,
        )
        raw, _, _ = op._generate_with_model(
            # 1024, not 512: the buffer can hold SEVERAL sentences when parts
            # arrive while a previous call is still running, and the reply
            # carries the whole translation plus its JSON envelope. At 512 a
            # multi-sentence buffer could be cut off — and because process()
            # clears everything it judged, the truncated tail was simply lost
            # (seen once in a scored run: a fully-transcribed sentence never
            # reached the panel). Still under the _LIVE_BUDGET_CEILING of 1024,
            # so this stays in the live Ollama lane.
            model, prompt, system, num_predict=1024, temperature=0.2
        )
        complete, translation = parse_completeness_response(raw)
        if not complete:
            # Observability: a verdict of "incomplete" and a malformed reply
            # look identical to callers — the log tells them apart.
            logger.info(
                f"[TranslatorService] {mode} verdict: incomplete/unparseable "
                f"(raw {len(raw or '')} chars): {(raw or '')[:120]!r}"
            )
        if forced and not complete:
            # Forced mode must deliver: fall back to the plain translator
            # rather than withholding the user's final words.
            return True, _translate_sync(text, target_language, source_language)
        return complete, translation
    except Exception as e:  # noqa: BLE001 — must never propagate
        logger.warning(f"[TranslatorService] judge+translate failed (swallowed): {e}")
        if forced:
            return True, _translate_sync(text, target_language, source_language)
        return False, ""


class TranslationAccumulator:
    """Per-session buffer that translates complete thoughts, not raw fragments.

    Used ONLY by the Whisper translator path (live.py). AssemblyAI-routed
    translator languages keep the direct per-segment maybe_translate_segment
    path. The transcript panel is untouched — this gates only what feeds the
    translation panel and when.

    Flow: live.py's on_final calls append() synchronously (so buffer state
    never races task scheduling) then schedules process() fire-and-forget.
    process() makes ONE NORMAL-mode call on the whole buffer: complete ->
    translate+send+clear; incomplete -> keep buffering and (re)arm the
    timeout, which FORCED-translates whatever accumulated if the speaker has
    gone quiet. finalize() does a last forced flush at session teardown.

    All async methods serialize on one lock and never raise.
    """

    def __init__(
        self,
        websocket,
        session_id: str,
        source_lang: str,
        target_lang: str,
        timeout_seconds: float = TRANSLATOR_BUFFER_TIMEOUT_SECONDS,
        max_incomplete: int = TRANSLATOR_BUFFER_MAX_INCOMPLETE,
        max_words: int = TRANSLATOR_BUFFER_MAX_WORDS,
    ):
        self._websocket = websocket
        self._session_id = session_id
        self._source_lang = source_lang
        self._target_lang = target_lang
        self._timeout = timeout_seconds
        self._max_incomplete = max_incomplete
        self._max_words = max_words
        self._parts: List[str] = []
        self._elapsed = 0.0
        self._incomplete_streak = 0
        # True while the newest buffered part was cut mid-speech by the STT's
        # latency cap (see append(mid_sentence=...)).
        self._tail_is_mid_sentence = False
        self._lock = asyncio.Lock()
        self._timer: Optional[asyncio.Task] = None

    # ── buffering ────────────────────────────────────────────────────
    def append(self, text: str, elapsed_seconds: float = 0.0,
               mid_sentence: bool = False) -> None:
        """Synchronous append — call from on_final BEFORE scheduling process().

        `mid_sentence` says this chunk was cut by the STT's latency cap while
        the speaker was still talking (LiveTranslatorSTT.last_cut_forced), so
        the rest of the sentence is already in the next buffer. Defaults False,
        which is also the correct value for the AssemblyAI path (its turns end
        at real endpoints).
        """
        t = (text or "").strip()
        if t:
            self._parts.append(t)
            self._elapsed = elapsed_seconds
            self._tail_is_mid_sentence = bool(mid_sentence)

    # ── translation triggers ─────────────────────────────────────────
    async def process(self) -> None:
        """Judge the accumulated buffer (MODE=NORMAL); translate+clear if the
        model deems it a complete thought, else keep buffering. Never raises."""
        try:
            self._cancel_timer()
            async with self._lock:
                if not self._parts or not self._target_lang:
                    return
                snapshot = list(self._parts)
                text = " ".join(snapshot)
                # Anti-starvation: under continuous speech the quiet-timeout
                # never fires, so repeated "incomplete" verdicts or a fat
                # buffer escalate to a FORCED (always-delivers) call.
                caps_hit = (
                    self._incomplete_streak >= self._max_incomplete
                    or len(text.split()) >= self._max_words
                )
                force = (
                    caps_hit
                    # Already ends a sentence — don't spend a round trip
                    # asking whether it is finished.
                    or _ends_complete_thought(text)
                )

                # ── Send the sentences that are already finished ──────────
                # Terminal punctuation is proof of completeness, so the finished
                # part needs no verdict — only the trailing fragment does. This
                # is what keeps the panel in step with the speaker instead of
                # withholding 3 good sentences because a 4th is half-spoken and
                # then dumping all of them at once.
                if not caps_hit:
                    finished, trailing = _split_finished_sentences(text)
                    if finished:
                        _, translation = await asyncio.to_thread(
                            _judge_and_translate_sync,
                            finished, self._target_lang, self._source_lang, "FORCED",
                        )
                        if translation:
                            # Drop exactly what was judged, then put the unfinished
                            # tail back at the front. Parts that arrived during the
                            # call are preserved after it.
                            del self._parts[:len(snapshot)]
                            if trailing:
                                self._parts.insert(0, trailing)
                            self._incomplete_streak = 0
                            self._tail_is_mid_sentence = bool(trailing)
                            await self._send(finished, translation)
                            if self._parts:
                                self._arm_timer()
                            return
                        # Translation failed — fall through to the normal path
                        # rather than losing the buffer.

                # The STT's latency cap sliced this chunk mid-speech rather than
                # at a pause, so the rest of the sentence is already being
                # transcribed. Asking the judge now costs an LLM round trip and,
                # whenever it answers "complete" on the truncated half, splits
                # ONE spoken sentence into two panel entries — observed as
                # "…la revisión trimestral." followed by a lone "llamada."
                # Wait for the continuation unless a starvation cap overrides.
                if self._tail_is_mid_sentence and not caps_hit:
                    self._arm_timer()
                    return

                complete, translation = await asyncio.to_thread(
                    _judge_and_translate_sync,
                    text, self._target_lang, self._source_lang,
                    "FORCED" if force else "NORMAL",
                )
                if complete and translation:
                    # Clear exactly what was judged; segments that arrived
                    # mid-call stay buffered for the next round.
                    del self._parts[:len(snapshot)]
                    self._incomplete_streak = 0
                    await self._send(text, translation)
                else:
                    self._incomplete_streak += 1
                if self._parts:
                    self._arm_timer()
        except Exception as e:  # noqa: BLE001 — never break the session
            logger.warning(f"[TranslatorService] accumulator process error (swallowed): {e}")

    async def finalize(self) -> None:
        """Forced flush of any remaining buffer at session teardown. Never raises."""
        try:
            self._cancel_timer()
            await self._flush_forced()
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[TranslatorService] accumulator finalize error (swallowed): {e}")

    # ── timeout fallback ─────────────────────────────────────────────
    def _arm_timer(self) -> None:
        self._cancel_timer()
        self._timer = asyncio.create_task(self._timeout_worker())

    def _cancel_timer(self) -> None:
        if self._timer is not None and not self._timer.done():
            self._timer.cancel()
        self._timer = None

    async def _timeout_worker(self) -> None:
        """Speaker went quiet with an 'incomplete' buffer: force-translate it.
        Deliberately much longer than the VAD pause threshold — it answers
        'was the thought abandoned', not 'did speech pause'.

        ⚠️ THE FLUSH MUST NOT BE CANCELLABLE ONCE IT STARTS. process() calls
        _cancel_timer() on every incoming segment, and this used to be a plain
        `await self._flush_forced()`. _flush_forced clears the buffer BEFORE
        translating, so a cancellation landing between the clear and the send
        destroyed the text outright — and `except CancelledError: pass` below
        swallowed every trace of it.

        That is how whole sentences vanished from the panel in live use: the
        forced translation SUCCEEDED, then the next segment arrived, cancelled
        this task mid-flight, and the finished translation was discarded with
        the source it came from. Cancelling while still SLEEPING is fine and
        expected — nothing has been taken from the buffer yet.
        """
        try:
            await asyncio.sleep(self._timeout)
        except asyncio.CancelledError:
            return  # superseded before we touched anything — nothing to save
        try:
            # Shielded: a cancel arriving now raises here, but the flush itself
            # runs to completion and delivers what it already pulled out.
            await asyncio.shield(self._flush_forced())
        except asyncio.CancelledError:
            pass  # the shielded flush is still finishing on its own
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[TranslatorService] accumulator timeout error (swallowed): {e}")

    async def _flush_forced(self) -> None:
        """Force-translate the buffer and clear it. Never raises.

        ⚠️ This is where whole sentences used to VANISH. The buffer is cleared
        BEFORE the translate call (deliberately — see below), and the result was
        only sent `if translation:`. So whenever the forced call came back
        empty, the user's words were already gone from the buffer: never shown,
        never retried, and not even logged. Reproduced against a real Chinese
        session at 3 lost lines out of 12 — every one of them a line the judge
        had answered "incomplete", which parks text here for exactly this path.

        The clear-up-front is still right: this text is now THIS call's
        responsibility, and leaving it buffered would let it be re-prepended to
        whatever the speaker says next. What was missing is a second chance and
        a way to find out when even that fails.
        """
        async with self._lock:
            if not self._parts or not self._target_lang:
                return
            text = " ".join(self._parts)
            self._parts.clear()
            self._incomplete_streak = 0

            _, translation = await asyncio.to_thread(
                _judge_and_translate_sync,
                text, self._target_lang, self._source_lang, "FORCED",
            )
            if not translation:
                # The judge path returned nothing — a malformed or truncated
                # JSON envelope, or a transient provider failure (both of which
                # _judge_and_translate_sync swallows into ""). Retry on the
                # plain translator: no JSON to malform, and the pool hands out
                # a different key, so a transient failure can genuinely clear.
                translation = await asyncio.to_thread(
                    _translate_sync, text, self._target_lang, self._source_lang,
                )
            if translation:
                await self._send(text, translation)
            else:
                # Both attempts failed. The speech is lost either way, but it
                # must not be lost SILENTLY — this log is the only trace.
                logger.warning(
                    f"[TranslatorService] FORCED flush produced no translation; "
                    f"dropping {len(text)} chars of speech: {text[:120]!r}"
                )

    # ── output ───────────────────────────────────────────────────────
    async def _send(self, source_text: str, translated_text: str) -> None:
        # Nothing worth showing: a chunk that reduced to punctuation or
        # whitespace. Seen live as a lone "." in the translation panel when a
        # mid-sentence cut left the model almost nothing to work with.
        if not _HAS_CONTENT_RE.search(translated_text or ""):
            return
        payload = {
            "type": "translation",
            "source_text": source_text,
            "translated_text": translated_text,
            "source_lang": self._source_lang or "auto",
            "target_lang": self._target_lang,
            "elapsed_seconds": self._elapsed,
        }
        try:
            await self._websocket.send_json(payload)
        except Exception as send_err:  # noqa: BLE001
            logger.warning(f"[TranslatorService] accumulator send failed (swallowed): {send_err}")
