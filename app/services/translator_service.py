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
TRANSLATOR_BUFFER_MAX_INCOMPLETE = int(os.getenv("TRANSLATOR_BUFFER_MAX_INCOMPLETE", "2"))
TRANSLATOR_BUFFER_MAX_WORDS = int(os.getenv("TRANSLATOR_BUFFER_MAX_WORDS", "60"))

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

_JSON_BLOCK_RE = re.compile(r"\{.*\}", re.DOTALL)


def parse_completeness_response(raw: str) -> Tuple[bool, str]:
    """Parse the model's JSON verdict. Returns (complete, translation).

    Fail-safe: ANY malformed/unparseable response -> (False, "") — treated as
    "not complete yet" so garbled output is never shown to the user.
    """
    try:
        match = _JSON_BLOCK_RE.search(raw or "")
        if not match:
            return False, ""
        obj = json.loads(match.group(0))
        if not isinstance(obj, dict) or not obj.get("complete"):
            return False, ""
        translation = str(obj.get("translation") or "").strip()
        if not translation:
            return False, ""  # "complete" without a translation is malformed
        return True, translation
    except Exception:  # noqa: BLE001 — malformed JSON, truncated output, etc.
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
        # Heavy model when either side is a hard language — this call carries
        # more reasoning (grammar judgment + translation + JSON) than the old
        # plain translate, and this path explicitly trades speed for quality.
        hard = (
            (target_language or "").strip().lower() in _HARD_LANGS
            or src_name.lower() in _HARD_LANGS
        )
        model = settings.OLLAMA_MODEL if hard else settings.OLLAMA_INTERVIEW_MODEL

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
            model, prompt, system, num_predict=512, temperature=0.2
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
        self._lock = asyncio.Lock()
        self._timer: Optional[asyncio.Task] = None

    # ── buffering ────────────────────────────────────────────────────
    def append(self, text: str, elapsed_seconds: float = 0.0) -> None:
        """Synchronous append — call from on_final BEFORE scheduling process()."""
        t = (text or "").strip()
        if t:
            self._parts.append(t)
            self._elapsed = elapsed_seconds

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
                force = (
                    self._incomplete_streak >= self._max_incomplete
                    or len(text.split()) >= self._max_words
                )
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
        'was the thought abandoned', not 'did speech pause'."""
        try:
            await asyncio.sleep(self._timeout)
            await self._flush_forced()
        except asyncio.CancelledError:
            pass  # new segment arrived — process() took over
        except Exception as e:  # noqa: BLE001
            logger.warning(f"[TranslatorService] accumulator timeout error (swallowed): {e}")

    async def _flush_forced(self) -> None:
        async with self._lock:
            if not self._parts or not self._target_lang:
                return
            text = " ".join(self._parts)
            # Cleared regardless of outcome — a failed forced call must not
            # leave stale text to be re-prepended to future speech.
            self._parts.clear()
            self._incomplete_streak = 0
            _, translation = await asyncio.to_thread(
                _judge_and_translate_sync,
                text, self._target_lang, self._source_lang, "FORCED",
            )
            if translation:
                await self._send(text, translation)

    # ── output ───────────────────────────────────────────────────────
    async def _send(self, source_text: str, translated_text: str) -> None:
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
