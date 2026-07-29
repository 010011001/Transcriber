"""Unit tests for the VAD-endpointed chunked-Whisper Live Translator STT.

Covers VAD-based flushing (pause endpoint, forced cut, idle), silence gating,
overlap retention + transcript dedup, the rolling context prompt, WAV wrapping,
forced language, and the never-raises guarantee.

The VAD is replaced with a deterministic content-based fake (nonzero bytes =
speech) so tests don't depend on webrtcvad's classification of synthetic audio.
"""
import time
import wave

import pytest

import app.services.live_translator_stt as lts
from app.services.live_translator_stt import (
    LiveTranslatorSTT,
    _BYTES_PER_SEC,
    _VoiceDetector,
    dedup_overlap_text,
)


class ContentVAD:
    """Deterministic VAD stand-in: any nonzero byte in the frame = speech."""

    def is_speech(self, frame: bytes) -> bool:
        return any(frame)


def _speech(seconds: float) -> bytes:
    return b"\x10\x01" * int(seconds * lts.SAMPLE_RATE)


def _silence(seconds: float) -> bytes:
    return b"\x00\x00" * int(seconds * lts.SAMPLE_RATE)


def _stt(**kwargs) -> LiveTranslatorSTT:
    b = LiveTranslatorSTT(**kwargs)
    b._vad = ContentVAD()
    return b


class FakeWhisper:
    def __init__(self, texts=None):
        self.texts = list(texts or ["hi"])
        self.calls = []

    def transcribe_audio(self, path, skip_lyrics_retry=False, language=None,
                         context_prompt=None):
        self.calls.append({
            "path": path,
            "skip": skip_lyrics_retry,
            "language": language,
            "prompt": context_prompt,
        })
        text = self.texts.pop(0) if self.texts else "hi"
        return [{"text": text}] if text else []


# ── sizing / config ──────────────────────────────────────────────────────

def test_chunk_bytes_sizing():
    b = _stt(chunk_seconds=4.0)
    assert b._chunk_bytes == 4 * _BYTES_PER_SEC  # 128000


# ── VAD endpointing ──────────────────────────────────────────────────────

def test_flush_on_pause_endpoint():
    """Speech followed by ~600ms of silence flushes — no 4s timer needed."""
    b = _stt()
    b.add_audio(_speech(2.0))
    assert not b.should_flush()  # mid-speech, no pause, below cap
    b.add_audio(_silence(0.6))
    assert b.should_flush()


def test_no_flush_mid_speech_below_cap():
    b = _stt(chunk_seconds=8.0)
    b.add_audio(_speech(5.0))
    assert not b.should_flush()


def test_forced_cut_on_continuous_speech():
    """Pause-free speech is force-cut at the chunk cap (latency bound)."""
    b = _stt(chunk_seconds=2.0)
    b.add_audio(_speech(2.0))
    assert b.should_flush()


def test_idle_flush_with_speech():
    b = _stt(chunk_seconds=8.0)
    b.add_audio(_speech(1.0))
    assert not b.should_flush()
    b._last_add = time.time() - (lts.IDLE_FLUSH_SECONDS + 0.1)
    assert b.should_flush()


def test_no_flush_on_sub_word_blip():
    """A tiny speech blip inside silence never triggers a Whisper call."""
    b = _stt()
    b.add_audio(_silence(1.0))
    b.add_audio(_speech(0.09))  # < _MIN_SPEECH_MS
    b.add_audio(_silence(1.0))
    assert not b.should_flush()


# ── silence gating ───────────────────────────────────────────────────────

def test_silence_never_flushes_or_reaches_whisper():
    b = _stt()
    b._whisper = FakeWhisper()
    b.add_audio(_silence(10.0))
    assert not b.should_flush()
    assert not b.has_pending()
    assert b.flush() == ""
    assert b._whisper.calls == []  # Whisper never saw the dead air


def test_long_silence_buffer_trimmed_to_preroll():
    """Dead air doesn't accumulate: buffer capped at the pre-roll."""
    b = _stt()
    for _ in range(20):
        b.add_audio(_silence(1.0))
    assert len(b._buf) <= int(lts._PREROLL_SECONDS * _BYTES_PER_SEC)


def test_long_silence_after_flush_drops_overlap_tail():
    b = _stt(chunk_seconds=2.0, overlap_seconds=0.5)
    b._whisper = FakeWhisper(["hello"])
    b.add_audio(_speech(2.0))
    assert b.flush() == "hello"
    assert len(b._buf) > 0  # overlap tail retained
    b.add_audio(_silence(2.0))  # pause outlives any boundary word
    assert b._overlap_len == 0
    assert len(b._buf) <= int(lts._PREROLL_SECONDS * _BYTES_PER_SEC)


# ── flush mechanics / Whisper call ───────────────────────────────────────

def test_flush_wraps_wav_and_calls_whisper_with_language():
    captured = {}

    class WavCheckWhisper(FakeWhisper):
        def transcribe_audio(self, path, **kw):
            with wave.open(path, "rb") as wf:
                captured["rate"] = wf.getframerate()
                captured["channels"] = wf.getnchannels()
                captured["width"] = wf.getsampwidth()
            return super().transcribe_audio(path, **kw)

    b = _stt(language_code="tl")
    b._whisper = WavCheckWhisper(["Kumusta ka?"])
    b.add_audio(_speech(1.0))
    text = b.flush()

    assert text == "Kumusta ka?"
    call = b._whisper.calls[0]
    # 2026-07-29: the source language is NOT handed to Whisper as a lock any
    # more. Forcing it makes Whisper TRANSLATE mismatched speech into that
    # language instead of transcribing what was actually said — a Chinese→
    # English session filled its transcript with Chinese renderings of the
    # speaker's English. Auto-detect, biased by the rolling context prompt.
    assert call["language"] is None
    assert call["skip"] is True
    assert call["prompt"] is None  # first chunk: no context yet
    assert captured["rate"] == 16000
    assert captured["channels"] == 1
    assert captured["width"] == 2


def test_force_language_opt_in_still_locks_whisper():
    """The hard lock remains available via TRANSLATOR_FORCE_SOURCE_LANG."""
    b = _stt(language_code="tl", force_language=True)
    b._whisper = FakeWhisper(["Kumusta ka?"])
    b.add_audio(_speech(1.0))
    b.flush()
    assert b._whisper.calls[0]["language"] == "tl"


def test_detected_language_is_exposed_after_flush():
    """live.py reads this to skip translating speech that is already in the
    target language."""
    class DetectingWhisper(FakeWhisper):
        last_detected_language = "english"

    b = _stt(language_code="zh")
    b._whisper = DetectingWhisper(["Hello there"])
    b.add_audio(_speech(1.0))
    b.flush()
    assert b.last_detected_language == "english"


def test_flush_clears_pending():
    b = _stt()
    b._whisper = FakeWhisper()
    b.add_audio(_speech(1.0))
    assert b.has_pending()
    b.flush()
    assert not b.has_pending()
    assert b.flush() == ""  # nothing new to transcribe


def test_flush_never_raises():
    class BoomWhisper:
        def transcribe_audio(self, *a, **k):
            raise RuntimeError("groq down")

    b = _stt()
    b._whisper = BoomWhisper()
    b.add_audio(_speech(1.0))
    # Must swallow and return "" — a transcription failure can't break the session.
    assert b.flush() == ""


def test_auto_detect_when_no_language():
    b = _stt(language_code="")  # empty -> None -> Whisper auto-detect
    b._whisper = FakeWhisper()
    b.add_audio(_speech(1.0))
    b.flush()
    assert b._whisper.calls[0]["language"] is None


# ── overlap + boundary word capture ──────────────────────────────────────

def test_overlap_tail_retained_and_retranscribed():
    """The tail of chunk N prefixes chunk N+1, so a boundary word is heard
    whole in at least one chunk."""
    b = _stt(chunk_seconds=4.0, overlap_seconds=1.0)
    sent = []
    # Distinct text per chunk — identical text would (correctly) be deduped
    # as a pure repeat, and this test is about byte accounting, not dedup.
    b._transcribe = lambda pcm: sent.append(len(pcm)) or f"chunk {len(sent)}"

    b.add_audio(_speech(4.0))
    assert b.flush() == "chunk 1"
    overlap = b._overlap_bytes
    assert len(b._buf) == overlap          # tail retained
    assert b._overlap_len == overlap
    assert sent[0] == 4 * _BYTES_PER_SEC   # full chunk transcribed

    # Retained tail alone must NOT flush again (it's not new audio).
    assert not b.has_pending()
    assert not b.should_flush()
    assert b.flush() == ""

    # Next chunk re-includes the overlap prefix plus the new audio.
    b.add_audio(_speech(4.0))
    assert b.flush() == "chunk 2"
    assert sent[1] == overlap + 4 * _BYTES_PER_SEC


def test_overlap_region_deduped_in_output():
    """Words re-transcribed from the overlap audio are stripped, not emitted twice."""
    b = _stt(chunk_seconds=2.0, overlap_seconds=0.5)
    b._whisper = FakeWhisper([
        "magandang umaga po",
        "umaga po kayong lahat",  # first 2 words = overlap re-transcription
    ])
    b.add_audio(_speech(2.0))
    assert b.flush() == "magandang umaga po"
    b.add_audio(_speech(2.0))
    assert b.flush() == "kayong lahat"


def test_context_prompt_carries_prior_transcript():
    b = _stt(chunk_seconds=2.0, overlap_seconds=0.0)
    b._whisper = FakeWhisper(["Kumusta ka?", "Mabuti naman."])
    b.add_audio(_speech(2.0))
    b.flush()
    b.add_audio(_speech(2.0))
    b.flush()
    assert b._whisper.calls[0]["prompt"] is None
    assert b._whisper.calls[1]["prompt"] == "Kumusta ka?"


# ── dedup helper ─────────────────────────────────────────────────────────

def test_dedup_strips_multiword_overlap():
    assert dedup_overlap_text("we went to the market", "the market was busy") == "was busy"


def test_dedup_ignores_case_and_punctuation():
    assert dedup_overlap_text("See you tomorrow, John.", "tomorrow John! Bring the car") == "Bring the car"


def test_dedup_requires_two_word_match():
    # A genuinely repeated single word is never eaten.
    assert dedup_overlap_text("it was very very", "very good indeed") == "very good indeed"


def test_dedup_full_containment_returns_empty():
    assert dedup_overlap_text("salamat po sa inyo", "sa inyo") == ""


def test_dedup_no_overlap_unchanged():
    assert dedup_overlap_text("completely different", "words entirely") == "words entirely"


def test_dedup_single_word_pure_repeat_dropped():
    """A 1-word segment already in the overlap tail is a pure repeat — the
    >=2-word prefix rule structurally can't catch it; full containment must."""
    assert dedup_overlap_text("pupunta tayo. Saan?", "Saan?") == ""
    assert dedup_overlap_text("pupunta tayo. Saan?", "saan") == ""  # case/punct-insensitive


def test_dedup_short_phrase_pure_repeat_dropped():
    # Contained mid-tail, not only as a suffix.
    assert dedup_overlap_text("we went to the market today", "went to") == ""


def test_dedup_new_short_word_not_dropped():
    """A genuinely new short segment sharing nothing with the overlap passes."""
    assert dedup_overlap_text("pupunta tayo. Saan?", "Bakit?") == "Bakit?"


def test_dedup_shared_word_plus_new_content_not_full_duplicate():
    """One shared word + new content: not contained (rule 1) and below the
    2-word prefix bar (rule 2) — emitted unchanged, nothing silently dropped."""
    assert dedup_overlap_text("pupunta tayo. Saan?", "Saan tayo pupunta bukas") == "Saan tayo pupunta bukas"


def test_repeated_short_word_across_overlap_flushes():
    """Flush-level repro of the observed bug: the overlap window re-hears a
    short utterance on every subsequent chunk; it must be emitted only once,
    so the translation trigger (fired per emitted segment) also fires once."""
    b = _stt(chunk_seconds=2.0, overlap_seconds=0.5)
    b._whisper = FakeWhisper(["Saan?", "Saan?", "Saan?"])
    emitted = []
    for _ in range(3):
        b.add_audio(_speech(2.0))
        text = b.flush()
        if text:
            emitted.append(text)
    assert emitted == ["Saan?"]
    assert b._context_text == "Saan?"  # context/prompt not polluted by repeats


# ── VAD fallback ─────────────────────────────────────────────────────────

def test_energy_fallback_detects_speech_vs_silence():
    v = _VoiceDetector()
    v._vad = None  # force the energy fallback path
    assert v.is_speech(_silence(0.03)) is False
    assert v.is_speech(b"\x10\x08" * 480)  # loud frame


# ── 2026-07-08 prod repeats: intra-chunk loops + misaligned re-hears ──

def test_collapse_repeated_sentences_whisper_loop():
    # Whisper repetition-loop hallucination inside ONE chunk (seen on prod:
    # "Patuloy." x4 at the same timestamp).
    from app.services.live_translator_stt import collapse_repeated_sentences
    assert collapse_repeated_sentences("Patuloy. Patuloy. Patuloy. Patuloy.") == "Patuloy."
    assert collapse_repeated_sentences(
        "Hindi, dito yung pang-usap. Hindi, dito yung pang-usap."
    ) == "Hindi, dito yung pang-usap."


def test_collapse_keeps_non_adjacent_repeats_and_plain_text():
    from app.services.live_translator_stt import collapse_repeated_sentences
    # Non-adjacent repeats are genuine speech — untouched.
    s = "Opo. Talaga? Opo."
    assert collapse_repeated_sentences(s) == s
    # No sentence punctuation → single segment, unchanged.
    assert collapse_repeated_sentences("walang bantas dito") == "walang bantas dito"
    assert collapse_repeated_sentences("") == ""


def test_dedup_drops_misaligned_reheard_sentences():
    # Prod 2026-07-08: the overlap re-heard a two-sentence pair but the seam
    # didn't align word-for-word (context tail ended with a duplicated
    # sentence), so the old word-prefix rule missed it entirely.
    prev = ("Hindi yan, hindi ang gamit mo na yan. "
            "Hindi, dito yung pang-usap. Hindi, dito yung pang-usap.")
    new = ("Hindi yan, hindi ang gamit mo na yan. "
           "Hindi, dito yung pang-usap. "
           "Dito yan, yung sa tanggapan ni Idol yan.")
    assert dedup_overlap_text(prev, new) == "Dito yan, yung sa tanggapan ni Idol yan."


def test_dedup_reheard_sentences_all_dropped():
    prev = "Yung wheelchair? Oo na, hindi na nagamit namin."
    new = "Yung wheelchair? Oo na, hindi na nagamit namin."
    assert dedup_overlap_text(prev, new) == ""


def test_dedup_sentence_rule_keeps_genuinely_new_leading_sentence():
    prev = "Kumusta kayo. Salamat po."
    new = "Magandang umaga. Salamat po."
    # Leading sentence is new — sentence rule must not fire; and "Salamat po."
    # later in the segment is beyond the leading run, so it stays (could be a
    # genuine repeat later in speech).
    assert dedup_overlap_text(prev, new) == "Magandang umaga. Salamat po."


# ── Unspaced scripts (Chinese, Burmese, Japanese, Thai…) ────────────────
# These languages have no word spaces, so the word-level dedup rules see a
# whole chunk as "one word" and never strip the re-transcribed overlap tail —
# the exact duplication users reported for zh/my (Tagalog, spaced, was fine).
# The char-mode pipeline must dedup at character level and split sentences on
# CJK/Burmese punctuation.

def test_dedup_zh_full_containment_dropped():
    prev = "今天天气很好。我们去公园吧。"
    new = "我们去公园吧。"
    assert dedup_overlap_text(prev, new) == ""


def test_dedup_zh_overlap_prefix_stripped():
    prev = "今天天气很好。我们去公园吧"
    new = "我们去公园吧然后一起吃饭"
    assert dedup_overlap_text(prev, new) == "然后一起吃饭"


def test_dedup_zh_genuinely_new_untouched():
    prev = "今天天气很好。"
    new = "明天可能下雨"
    assert dedup_overlap_text(prev, new) == "明天可能下雨"


def test_dedup_zh_reheard_leading_sentence_dropped():
    # Whisper re-hears the previous sentence slightly offset at the seam, as a
    # whole sentence followed by new content.
    prev = "你叫什么名字？我叫小明。"
    new = "我叫小明。很高兴认识你。"
    assert dedup_overlap_text(prev, new) == "很高兴认识你。"


def test_collapse_zh_repeated_sentences():
    from app.services.live_translator_stt import collapse_repeated_sentences
    assert collapse_repeated_sentences("好的。好的。好的。") == "好的。"
    # Non-adjacent repeats stay.
    s = "好的。真的吗？好的。"
    assert collapse_repeated_sentences(s) == s


def test_dedup_my_burmese_containment_and_collapse():
    from app.services.live_translator_stt import collapse_repeated_sentences
    # Burmese sentence-final ။ must act as a sentence boundary.
    prev = "မင်္ဂလာပါ။ နေကောင်းလား။"
    new = "နေကောင်းလား။"
    assert dedup_overlap_text(prev, new) == ""
    assert collapse_repeated_sentences("ဟုတ်ကဲ့။ ဟုတ်ကဲ့။") == "ဟုတ်ကဲ့။"


def test_dedup_spaced_scripts_unaffected_by_char_mode():
    # Latin text with no CJK chars must keep the word-level rules: a single
    # shared word plus new content is never treated as a char-level overlap.
    prev = "sige na po salamat"
    new = "salamat ulit sa inyo"
    assert dedup_overlap_text(prev, new) == "salamat ulit sa inyo"


# ── chunk/overlap pairing invariant (2026-07-28 regression) ─────────────
#
# These two constants are a PAIR. MAX_CHUNK_SECONDS was cut 8.0 -> 4.0 for
# latency while DEFAULT_OVERLAP_SECONDS stayed at 2.5, which silently took the
# overlap from 31% of each forced chunk to 62% — every forced chunk became
# mostly RE-transcribed audio, the cross-chunk dedup had to strip far more text
# per chunk, and live transcription accuracy visibly degraded. Guard the ratio
# so tuning one without the other can't ship again.

def test_overlap_is_a_small_fraction_of_the_chunk():
    ratio = lts.DEFAULT_OVERLAP_SECONDS / lts.MAX_CHUNK_SECONDS
    assert ratio <= 0.15, (
        f"overlap is {ratio:.0%} of a forced chunk "
        f"({lts.DEFAULT_OVERLAP_SECONDS}s / {lts.MAX_CHUNK_SECONDS}s). Above ~15% "
        f"most of each chunk is re-transcribed audio and the dedup carries the "
        f"whole accuracy burden. Tune MAX_CHUNK_SECONDS and "
        f"DEFAULT_OVERLAP_SECONDS together."
    )


def test_forced_chunk_still_carries_mostly_new_audio():
    """A forced cut must advance the transcript, not re-chew the last one."""
    new_audio = lts.MAX_CHUNK_SECONDS - lts.DEFAULT_OVERLAP_SECONDS
    assert new_audio >= 2.0, (
        f"only {new_audio}s of new speech per forced chunk — the buffer is "
        f"barely moving forward"
    )
