"""Chunked Whisper STT for the Live Translator (Feature 1 language fix).

AssemblyAI streaming can't transcribe many languages (e.g. Tagalog). Groq
Whisper (`whisper-large-v3`) supports ~99 languages but is a FILE API, not a
stream. This helper bridges the gap: it buffers incoming PCM16 (16kHz mono)
frames and transcribes them chunk-by-chunk via Groq Whisper — giving a
near-live, "chunked pseudo-streaming" transcript.

Chunk boundaries are VAD-driven (webrtcvad), not clock-driven: a chunk is cut
when the speaker pauses (~550ms of detected silence), so Whisper sees whole
utterances instead of audio sliced mid-word every N seconds. Three extra
accuracy measures:

  * Silence gating — buffers with no detected speech are never sent to
    Whisper (its known failure mode on silence is hallucinating text).
  * Chunk overlap — the tail of each flushed chunk is re-fed into the next
    one so a word straddling the boundary is captured whole in at least one
    chunk; the duplicated words are stripped from the second transcript.
  * Rolling context prompt — the tail of the transcript so far is passed as
    Whisper's `prompt` so each chunk is decoded with knowledge of what was
    just said (helps homophones/proper nouns across boundaries).

Used by BOTH the Live Translator (`translator` live mode) and the TTS
Translator's live-preview WS (`/ws/tts-translator`) — everything else stays
on AssemblyAI. Trade-off: ~utterance-length latency (a pause-cut chunk lands
shortly after the speaker pauses) vs AAI's sub-second. Continuous speech with
no pauses is force-cut at MAX_CHUNK_SECONDS — see the tuning note there;
that cap, not the Whisper call itself, is the dominant latency source for a
fluent speaker who doesn't pause.
"""
import logging
import os
import re
import tempfile
import time
import wave
from typing import Optional

logger = logging.getLogger(__name__)

# PCM assumptions (must match the client worklet output + AAI path): 16kHz mono
# signed 16-bit little-endian.
SAMPLE_RATE = 16000
SAMPLE_WIDTH = 2          # bytes per sample (16-bit)
CHANNELS = 1
_BYTES_PER_SEC = SAMPLE_RATE * SAMPLE_WIDTH * CHANNELS  # 32000

# webrtcvad accepts 10/20/30ms frames at 16kHz.
_VAD_FRAME_MS = 30
_VAD_FRAME_BYTES = SAMPLE_RATE * SAMPLE_WIDTH * _VAD_FRAME_MS // 1000  # 960

# ── Tunables (env-overridable, like the AAI turn-detection params) ──────
# Cut a chunk once the speaker has paused this long. webrtcvad adds ~60-90ms
# of hangover after speech ends, so the effective real-world pause is ~+90ms.
VAD_ENDPOINT_MS = int(os.getenv("TRANSLATOR_VAD_ENDPOINT_MS", "500"))
# Continuous speech with no pause is force-cut at this length (latency cap).
#
# 2026-07-28, SETTLED BY MEASUREMENT after 8.0 -> 4.0 -> 3.0 -> 6.0. Same 23s
# of speech through the real pipeline at four settings, scored on transcript
# accuracy and on when the last translation actually reached the panel:
#
#   chunk/overlap | accuracy | forced cuts | final lag
#      3.0 / 0.2  |   79.2%  |      6      |    9.1s
#      5.0 / 0.4  |   94.3%  |      1      |    4.3s
#      6.0 / 0.5  |   94.3%  |      1      |    2.5s   <- chosen
#      8.0 / 0.6  |   94.3%  |      0      |    2.2s
#
# ⚠️ SHORTENING THIS MAKES THE TRANSLATOR *SLOWER*, WHICH IS WHY IT LOOKS SO
# TEMPTING AND IS SO WRONG. A short cap doesn't just cost accuracy at the
# seams ("November" transcribed as "no vember", "$4.2 million" as "4.2%") — it
# forces most cuts to land MID-SENTENCE, and a mid-sentence chunk is held for
# its continuation rather than translated alone (see TranslationAccumulator).
# Those holds cascade, so output arrives late and lumped together: 6 forced
# cuts at 3.0s produced a 9.1s final lag, versus 1 forced cut and 2.5s at 6.0s.
# Latency here is dominated by how often we cut mid-sentence, NOT by chunk
# length. The Groq call itself is ~0.15-0.20s flat from 2s to 8s of audio.
#
# 6.0 over 8.0 because they score identically while 6.0 caps the worst case —
# a true monologue with no pause at all — two seconds sooner.
#
# ⚠️ This and DEFAULT_OVERLAP_SECONDS are a PAIR. Tuning one alone is what
# caused the 4.0/2.5 regression (62% of every chunk re-transcribed). Guarded by
# test_overlap_is_a_small_fraction_of_the_chunk.
MAX_CHUNK_SECONDS = float(os.getenv("TRANSLATOR_MAX_CHUNK_SECONDS", "6.0"))
# Tail of each chunk re-fed into the next so boundary words aren't clipped.
#
# 2026-07-28: 2.5 -> 0.2 -> 0.5, paired with the 6.0s cap above (8.3% of a
# forced chunk; the old 2.5s against a 4.0s cap was 62%, which buried the dedup
# and cost real accuracy).
#
# Why it can be this small: chunks are normally cut by VAD at a >=500ms PAUSE,
# and a pause is precisely where no word straddles the boundary — overlap buys
# nothing on those cuts, it only hands the dedup more text to get wrong. It
# earns its keep only on a FORCED mid-speech cut, where a word genuinely can be
# split; Whisper also has the rolling `context_prompt` to reconstruct from.
#
# Why not smaller: 0.2s is under one spoken word, and at that width the sweep
# showed real seam damage — "November" came back as "no vember", and a duplicated
# clause ("I will be back and I will brief the board") survived dedup. 0.5s
# covers a whole word while staying a small fraction of the chunk.
DEFAULT_OVERLAP_SECONDS = float(os.getenv("TRANSLATOR_OVERLAP_SECONDS", "0.5"))
# 0=lenient .. 3=aggressive speech/non-speech classification.
VAD_AGGRESSIVENESS = int(os.getenv("TRANSLATOR_VAD_AGGRESSIVENESS", "2"))

# Whether the user's chosen source language is passed to Whisper as a hard
# `language=` lock, or left to auto-detect.
#
# 2026-07-29: default flipped to OFF (auto-detect). Forcing it is actively
# harmful the moment the speaker says something in another language, which in a
# translator is not an edge case — people demo it, quote things, code-switch, or
# simply pick the wrong source in the dropdown. Whisper handed audio that does
# not match its forced `language` does not transcribe it; it TRANSLATES it into
# that language. Reported live from a Chinese->English session where the speaker
# was talking English and the transcript panel filled with Chinese renderings of
# their own words ("這個包括了不只LLEAGUE CLASSIC的PASS…"). It was also
# unstable rather than consistently wrong — earlier lines in the same session
# came out correctly in English — which is exactly what a mismatched language
# lock looks like.
#
# Auto-detect is not unguarded: every chunk still carries the rolling
# `context_prompt` (the tail of the transcript so far), so a conversation that
# really is in the chosen language keeps biasing Whisper toward it, while a
# speaker who switches is followed instead of being mistranslated.
#
# Set TRANSLATOR_FORCE_SOURCE_LANG=true to restore the hard lock.
FORCE_SOURCE_LANGUAGE = os.getenv("TRANSLATOR_FORCE_SOURCE_LANG", "").strip().lower() in ("1", "true", "yes")

# Flush a smaller buffer if we've been idle (no new audio) this long, so a
# short final utterance isn't stranded in the buffer.
IDLE_FLUSH_SECONDS = 1.5
# Don't bother transcribing buffers shorter than this (avoids empty/noise calls).
MIN_FLUSH_SECONDS = 0.6
# Minimum detected speech before any flush fires (ignores sub-word blips).
_MIN_SPEECH_MS = 240
# During silence, keep this much recent audio so a speech onset isn't clipped.
_PREROLL_SECONDS = 0.45
# After this much silence with no new speech, the overlap tail is discarded
# too (a long pause means no word straddles the boundary) and the buffer is
# trimmed to the pre-roll — silence never accumulates or reaches Whisper.
_SILENCE_TRIM_MS = 1200
# Rolling transcript tail carried as Whisper's context prompt.
_CONTEXT_CHARS = 300

_WORD_NORM_RE = re.compile(r"[\W_]+", re.UNICODE)


def _norm_word(w: str) -> str:
    return _WORD_NORM_RE.sub("", w).lower()


_SENT_SPLIT_RE = re.compile(r"(?<=[.!?…])\s+")

# Unspaced-script handling: Chinese/Japanese/Thai/Burmese/Khmer/Lao/Tibetan
# text has no word spaces, so the word-level dedup rules see a whole chunk as
# "one word" and never strip the re-transcribed overlap — users saw duplicated
# fragments in zh/my while spaced Tagalog was fine. For these scripts the same
# three dedup rules run at CHARACTER level, and sentences split on the
# scripts' own terminators (。！？ ။ ។ ། ...), which the Latin regex above
# can't see. Mode is decided from the text itself (not the language hint) so
# auto-detected sessions behave correctly too.
_UNSPACED_CHAR_RE = re.compile(
    "["
    "\u3040-\u30ff"   # Hiragana + Katakana
    "\u3400-\u4dbf"   # CJK extension A
    "\u4e00-\u9fff"   # CJK unified
    "\uf900-\ufaff"   # CJK compatibility
    "\uff66-\uff9f"   # halfwidth Katakana
    "\u0e00-\u0e7f"   # Thai
    "\u0e80-\u0eff"   # Lao
    "\u1000-\u109f"   # Myanmar (Burmese)
    "\u1780-\u17ff"   # Khmer
    "\u0f00-\u0fff"   # Tibetan
    "]"
)
# CJK/Burmese/Khmer/Tibetan sentence terminators need no trailing space; the
# Latin alternative still requires one (so "3.14" never splits).
_SENT_SPLIT_CJK_RE = re.compile(
    r"(?<=[。．！？；…၊။។៕།༎])\s*|(?<=[.!?…])\s+"
)


def _is_unspaced(text: str) -> bool:
    norm = _WORD_NORM_RE.sub("", text)
    if not norm:
        return False
    return len(_UNSPACED_CHAR_RE.findall(norm)) / len(norm) >= 0.3


def _norm_chars(text: str) -> str:
    """Punctuation/whitespace-free lowercase character string (char mode)."""
    return _WORD_NORM_RE.sub("", text).lower()


def _split_sentences(text: str, char_mode: bool) -> list:
    rx = _SENT_SPLIT_CJK_RE if char_mode else _SENT_SPLIT_RE
    return [s for s in rx.split(text.strip()) if s]


def _sent_key(s: str, char_mode: bool) -> str:
    if char_mode:
        return _norm_chars(s)
    return " ".join(_norm_word(w) for w in s.split()).strip()


def _norm_sentence(s: str) -> str:
    return _sent_key(s, False)


def _cut_after_norm_chars(text: str, k: int) -> str:
    """Drop the prefix of `text` covering the first k normalized characters
    (char-mode rule 3 cut), plus any punctuation/space left dangling."""
    seen = 0
    for i, ch in enumerate(text):
        if _WORD_NORM_RE.sub("", ch):
            seen += 1
            if seen == k:
                return text[i + 1:].lstrip(" \t　。．！？；…、，,.!?၊။។៕།༎")
    return ""


def collapse_repeated_sentences(text: str) -> str:
    """Collapse CONSECUTIVE duplicate sentences inside one chunk.

    Whisper's classic repetition-loop hallucination emits the same sentence
    back-to-back ("Patuloy. Patuloy. Patuloy.") within a single transcription.
    dedup_overlap_text can't see these (it only compares against PREVIOUS
    output), and once they reach the context tail they also break its
    word-alignment, letting later cross-chunk repeats through. Collapsing
    consecutive duplicates keeps one occurrence; non-adjacent repeats
    (genuine speech) are untouched.
    """
    if not text:
        return text
    char_mode = _is_unspaced(text)
    sents = _split_sentences(text, char_mode)
    out: list = []
    for s in sents:
        if out and _sent_key(s, char_mode) and _sent_key(s, char_mode) == _sent_key(out[-1], char_mode):
            continue
        out.append(s)
    return ("" if char_mode else " ").join(out)


def _dedup_overlap_chars(prev_text: str, new_text: str, max_chars: int = 48) -> str:
    """Char-mode counterpart of dedup_overlap_text's three rules.

    Comparisons run on punctuation/whitespace-free character strings; the
    surviving text keeps its original form. Rule 3 requires a >=4-char match
    (~2 CJK words) so a genuinely repeated short word followed by new content
    is never eaten — the same guarantee as the >=2-word rule in word mode.
    """
    prev_n = _norm_chars(prev_text)
    new_n = _norm_chars(new_text)
    if not prev_n or not new_n:
        return new_text

    # Rule 1: pure repeat — new segment fully contained in the overlap tail.
    if new_n in prev_n[-max_chars:]:
        return ""

    # Rule 2: re-heard leading sentences (split on the script's own
    # terminators — 。！？ ။ etc.).
    prev_sents = [k for k in (_sent_key(s, True) for s in _split_sentences(prev_text, True)) if k][-4:]
    new_sents = _split_sentences(new_text, True)
    i = 0
    while i < len(new_sents) and _sent_key(new_sents[i], True) and _sent_key(new_sents[i], True) in prev_sents:
        i += 1
    if i:
        new_text = "".join(new_sents[i:]).strip()
        if not new_text:
            return ""
        new_n = _norm_chars(new_text)

    # Rule 3: partial overlap — strip the duplicated leading characters (>=4).
    limit = min(len(prev_n), len(new_n), max_chars)
    for k in range(limit, 3, -1):
        if prev_n[-k:] == new_n[:k]:
            return _cut_after_norm_chars(new_text, k)
    return new_text


def dedup_overlap_text(prev_text: str, new_text: str, max_words: int = 16) -> str:
    """Strip from new_text the words already emitted at the end of prev_text
    (the re-transcribed overlap region). Three rules, checked in order:

    1. Full containment: the ENTIRE new segment already appears contiguously
       in the overlap tail of prev_text — a pure repeat, dropped regardless of
       length. This is what catches a short utterance ("Saan?") the overlap
       window re-hears on every subsequent flush; a word-count threshold
       structurally can't (a 1-word segment can never satisfy a >=2-word match).
    2. Re-heard leading sentences: leading sentences of the new segment that
       already appear (as whole sentences) among the last few emitted
       sentences are dropped, tolerant of seam misalignment that rule 3's
       strict word alignment can't absorb.
    3. Prefix strip: the new segment's leading words match prev_text's tail.
       Requires a >=2-word match so a genuinely repeated single word followed
       by new content is never eaten.

    A segment with any new content beyond the overlap fails rule 1 and at most
    loses its re-heard leading sentences/matched prefix under rules 2-3 — real
    new speech can't be silently dropped. Comparison ignores case/punctuation;
    surviving words keep their original form.
    """
    if not prev_text or not new_text:
        return new_text
    # Unspaced scripts: same three rules, character-level (word splitting is
    # meaningless without spaces — a whole zh/my chunk is "one word" and the
    # word rules below structurally never strip the re-heard overlap).
    if _is_unspaced(new_text):
        return _dedup_overlap_chars(prev_text, new_text)
    prev_w = prev_text.split()
    new_w = new_text.split()
    prev_n = [_norm_word(w) for w in prev_w]
    new_n = [_norm_word(w) for w in new_w]

    # Rule 1: pure repeat — new segment fully contained in the overlap tail.
    tail_n = prev_n[-max_words:]
    if any(new_n) and len(new_n) <= len(tail_n):
        for i in range(len(tail_n) - len(new_n) + 1):
            if tail_n[i:i + len(new_n)] == new_n:
                return ""

    # Rule 2: re-heard leading SENTENCES. The overlap window re-transcribes
    # the tail of the previous chunk, but Whisper doesn't always reproduce it
    # word-for-word at the seam, so the strict suffix<->prefix alignment of
    # rule 3 can miss whole re-heard sentences (seen live 2026-07-08: a
    # two-sentence pair re-emitted 6s later). Drop leading sentences of the
    # new segment whose normalized form appears among the last few sentences
    # already emitted; stop at the first genuinely new sentence.
    prev_sents = [_norm_sentence(s) for s in _SENT_SPLIT_RE.split(prev_text.strip())]
    prev_sents = [s for s in prev_sents if s][-4:]
    new_sents = _SENT_SPLIT_RE.split(new_text.strip())
    i = 0
    while i < len(new_sents) and _norm_sentence(new_sents[i]) and _norm_sentence(new_sents[i]) in prev_sents:
        i += 1
    if i:
        new_text = " ".join(new_sents[i:])
        if not new_text:
            return ""
        new_w = new_text.split()
        new_n = [_norm_word(w) for w in new_w]

    # Rule 3: partial overlap — strip the duplicated leading words (>=2).
    limit = min(len(prev_w), len(new_w), max_words)
    for k in range(limit, 1, -1):
        if prev_n[-k:] == new_n[:k]:
            return " ".join(new_w[k:])
    return new_text


class _VoiceDetector:
    """Thin wrapper over webrtcvad with a mean-amplitude fallback so a missing
    native wheel degrades to energy gating instead of breaking live sessions.
    """

    # 16-bit mean-abs amplitude above which a frame counts as speech (fallback only).
    _ENERGY_THRESHOLD = 130

    def __init__(self, aggressiveness: int = VAD_AGGRESSIVENESS):
        self._vad = None
        try:
            import webrtcvad
            self._vad = webrtcvad.Vad(aggressiveness)
        except Exception as e:  # noqa: BLE001 — VAD is an enhancement, not a hard dep
            logger.warning(f"[LiveTranslatorSTT] webrtcvad unavailable ({e}); using energy fallback")

    def is_speech(self, frame: bytes) -> bool:
        if self._vad is not None:
            try:
                return self._vad.is_speech(frame, SAMPLE_RATE)
            except Exception:  # noqa: BLE001 — malformed frame: fail open
                return True
        import array
        samples = array.array("h", frame)
        if not samples:
            return False
        return (sum(abs(s) for s in samples) / len(samples)) >= self._ENERGY_THRESHOLD


class LiveTranslatorSTT:
    """Per-session PCM buffer that transcribes in VAD-endpointed chunks via
    Groq Whisper.

    Not thread-safe by design — driven from a single WebSocket receive loop.
    """

    def __init__(
        self,
        language_code: Optional[str] = None,
        chunk_seconds: float = MAX_CHUNK_SECONDS,
        overlap_seconds: float = DEFAULT_OVERLAP_SECONDS,
        force_language: bool = FORCE_SOURCE_LANGUAGE,
    ):
        # ISO-639-1 code the user picked as the source (e.g. "zh", "tl").
        self._language = (language_code or "").strip() or None
        # Whether that code is HANDED TO WHISPER as a hard lock, or kept only
        # as context. Default is off — see FORCE_SOURCE_LANGUAGE.
        self._force_language = bool(force_language)
        # Language Whisper reported for the most recent flush, lowercase as the
        # API gives it ("english", "chinese"). Only meaningful while
        # auto-detecting; a forced language is just echoed back.
        self.last_detected_language = ""
        # Forced-cut cap for pause-free continuous speech.
        self._chunk_bytes = int(chunk_seconds * _BYTES_PER_SEC)
        # Tail of each flushed chunk re-fed into the next one so a word split
        # across the boundary isn't clipped. Kept sample-aligned (16-bit).
        self._overlap_bytes = (int(overlap_seconds * _BYTES_PER_SEC) // SAMPLE_WIDTH) * SAMPLE_WIDTH
        self._buf = bytearray()
        # Bytes at the front of _buf that are re-fed overlap from the previous
        # chunk — already transcribed, excluded from "new audio" accounting.
        self._overlap_len = 0
        self._last_add = time.time()
        # VAD state: partial frame carry + per-chunk speech/silence tallies.
        self._vad = _VoiceDetector()
        self._vad_carry = bytearray()
        self._speech_ms = 0            # detected speech since last flush
        self._trailing_silence_ms = 0  # consecutive silence at buffer end
        # Rolling tail of emitted transcript: Whisper prompt + dedup reference.
        self._context_text = ""
        # Lazily created so tests can patch the service.
        self._whisper = None
        # Why the most recent flush() cut where it did. True = the latency cap
        # fired mid-speech (MAX_CHUNK_SECONDS), so the sentence is NOT finished
        # and the rest is already being buffered. False = a natural endpoint (a
        # VAD pause, an idle gap, or an explicit tail flush at session end).
        #
        # The translator reads this: a mid-sentence cut must not be translated
        # on its own, or one spoken sentence lands in the panel as two entries
        # ("…the quarterly review" / "call."). See TranslationAccumulator.
        self._pending_cut_forced = False
        self.last_cut_forced = False

    # ── buffering ────────────────────────────────────────────────────
    def add_audio(self, pcm: bytes) -> None:
        if not pcm:
            return
        self._buf.extend(pcm)
        self._last_add = time.time()

        # Classify complete 30ms frames; carry the remainder.
        self._vad_carry.extend(pcm)
        while len(self._vad_carry) >= _VAD_FRAME_BYTES:
            frame = bytes(self._vad_carry[:_VAD_FRAME_BYTES])
            del self._vad_carry[:_VAD_FRAME_BYTES]
            if self._vad.is_speech(frame):
                self._speech_ms += _VAD_FRAME_MS
                self._trailing_silence_ms = 0
            else:
                self._trailing_silence_ms += _VAD_FRAME_MS

        # Silence gate: no real speech since the last flush (sub-word blips
        # don't count) and the pause has outlived any boundary word — drop the
        # overlap tail and cap the buffer at the pre-roll so dead air never
        # reaches Whisper.
        if self._speech_ms < _MIN_SPEECH_MS and self._trailing_silence_ms >= _SILENCE_TRIM_MS:
            keep = int(_PREROLL_SECONDS * _BYTES_PER_SEC)
            if len(self._buf) > keep:
                del self._buf[:len(self._buf) - keep]
            self._overlap_len = 0
            self._speech_ms = 0  # any blip audio was just discarded

    def _new_bytes(self) -> int:
        return len(self._buf) - self._overlap_len

    def should_flush(self) -> bool:
        """True when VAD detects an utterance end, the forced-cut cap is hit,
        or a short speech buffer has gone idle. Never true without speech.

        Also records WHY we are cutting, which the caller reads back as
        `last_cut_forced` after flush() — see that attribute.
        """
        if self._speech_ms < _MIN_SPEECH_MS:
            return False
        # Natural endpoint: the speaker paused.
        if self._trailing_silence_ms >= VAD_ENDPOINT_MS:
            self._pending_cut_forced = False
            return True
        # Latency cap: continuous speech with no pause. This one lands
        # MID-SENTENCE by definition — the speaker hasn't finished.
        if len(self._buf) >= self._chunk_bytes:
            self._pending_cut_forced = True
            return True
        # No new audio arriving (mic gap): don't strand a short utterance.
        if (
            self._new_bytes() >= int(MIN_FLUSH_SECONDS * _BYTES_PER_SEC)
            and (time.time() - self._last_add) >= IDLE_FLUSH_SECONDS
        ):
            self._pending_cut_forced = False
            return True
        return False

    def has_pending(self) -> bool:
        return (
            self._speech_ms >= _MIN_SPEECH_MS
            and self._new_bytes() >= int(MIN_FLUSH_SECONDS * _BYTES_PER_SEC)
        )

    # ── transcription ────────────────────────────────────────────────
    def flush(self) -> str:
        """Transcribe the buffered audio and clear it. Returns text ("" on failure/empty).

        NEVER raises — a transcription failure must not break the live session.
        """
        if (
            self._new_bytes() < int(MIN_FLUSH_SECONDS * _BYTES_PER_SEC)
            or self._speech_ms < _MIN_SPEECH_MS
        ):
            return ""
        # Publish the cut reason for this flush, then reset it: a flush() called
        # WITHOUT should_flush() (the tail flush at session teardown) is a
        # natural end, not a mid-sentence slice.
        self.last_cut_forced = self._pending_cut_forced
        self._pending_cut_forced = False

        pcm = bytes(self._buf)
        self._buf.clear()
        if self._overlap_bytes and len(pcm) > self._overlap_bytes:
            # Retain the tail as the next chunk's prefix. _overlap_len keeps it
            # out of the new-audio accounting, so it never re-flushes alone.
            self._buf.extend(pcm[-self._overlap_bytes:])
        self._overlap_len = len(self._buf)
        self._speech_ms = 0
        # _trailing_silence_ms carries over — the retained tail ends in the
        # same audio the counter was measuring.

        raw = self._transcribe(pcm)
        if not raw:
            return ""
        # Squash Whisper repetition-loops BEFORE cross-chunk dedup so a
        # hallucinated repeat can't pollute the context tail.
        raw = collapse_repeated_sentences(raw)
        text = dedup_overlap_text(self._context_text, raw)
        if text:
            self._context_text = f"{self._context_text} {text}".strip()[-_CONTEXT_CHARS:]
        return text

    def _transcribe(self, pcm: bytes) -> str:
        tmp_path = None
        try:
            fd, tmp_path = tempfile.mkstemp(suffix=".wav", prefix="livetrans_")
            os.close(fd)
            with wave.open(tmp_path, "wb") as wf:
                wf.setnchannels(CHANNELS)
                wf.setsampwidth(SAMPLE_WIDTH)
                wf.setframerate(SAMPLE_RATE)
                wf.writeframes(pcm)

            if self._whisper is None:
                from app.services.groq_whisper import GroqWhisperService
                self._whisper = GroqWhisperService()

            segments = self._whisper.transcribe_audio(
                tmp_path,
                skip_lyrics_retry=True,
                # None = auto-detect. Passing the user's pick as a hard lock
                # makes Whisper TRANSLATE mismatched speech instead of
                # transcribing it — see FORCE_SOURCE_LANGUAGE.
                language=self._language if self._force_language else None,
                context_prompt=self._context_text or None,
            )
            self.last_detected_language = getattr(
                self._whisper, "last_detected_language", ""
            )
            return " ".join(s.get("text", "") for s in segments).strip()
        except Exception as e:  # noqa: BLE001 — never propagate into the session
            logger.warning(f"[LiveTranslatorSTT] chunk transcription failed (swallowed): {e}")
            return ""
        finally:
            if tmp_path and os.path.exists(tmp_path):
                try:
                    os.remove(tmp_path)
                except OSError:
                    pass
