"""Speaking a reply in pieces, so the caller does not sit in silence.

Reported: "the text is already there but it will take 5-10 seconds before it
will speak". Synthesis was one call for the whole reply. Measured against the
live API: 0.6s for a short sentence, 3.0s for a four-sentence answer — and the
WAV for that answer is 918 KB, ~1.2 MB base64'd onto the socket, so on any
ordinary connection the TRANSFER is most of the wait.
"""
import time

import pytest

from app.services import voice_agent_service as va
from app.routes import voice_agent as VA


# ── the split ──────────────────────────────────────────────────────────────

def test_the_first_chunk_is_one_sentence():
    """It exists to start the sound, not to fill a quota."""
    chunks = va.speech_chunks(
        "Friday at nine is free. Would you like me to book that? I can also do ten.")
    assert chunks[0] == "Friday at nine is free."


def test_the_rest_is_not_split_needlessly():
    """Every extra chunk is another round trip, and only the first one is
    holding up the silence."""
    chunks = va.speech_chunks(
        "Friday at nine is free. Would you like me to book that? I can also do ten.")
    assert len(chunks) == 2


def test_nothing_is_lost_or_duplicated():
    text = ("Your check-up is booked for Friday at nine. I've recorded it under your "
            "phone number. Since the email cannot receive mail, no confirmation will "
            "be sent. If you have a working address, I can add it now.")
    joined = " ".join(va.speech_chunks(text))
    assert joined == text


def test_a_single_sentence_is_left_whole():
    """Never split mid-sentence: Orpheus puts the prosody of a full stop
    wherever the text ends, so a chunk cut at a comma is audibly wrong."""
    long_one = ("This is one very long sentence with no full stop in it at all that "
                "simply keeps going for quite a while longer than any chunk limit")
    assert va.speech_chunks(long_one) == [long_one]


def test_a_short_reply_is_a_single_chunk():
    assert va.speech_chunks("Friday at nine is free.") == ["Friday at nine is free."]


@pytest.mark.parametrize("text", ["", "   ", None])
def test_nothing_to_say_produces_nothing(text):
    assert va.speech_chunks(text) == []


def test_later_chunks_may_be_larger_than_the_first():
    assert va.LATER_CHUNK_MAX_CHARS > va.FIRST_CHUNK_MAX_CHARS


# ── the mic must not reopen mid-answer ─────────────────────────────────────

def _controller():
    c = VA.VoiceTurnController.__new__(VA.VoiceTurnController)
    c.speaking_until = 0.0
    return c


def _wav(seconds):
    """A WAV header describing `seconds` of 24kHz 16-bit mono, plus its data."""
    import struct
    rate, bits, ch = 24000, 16, 1
    n = int(rate * seconds) * (bits // 8) * ch
    return (b"RIFF" + struct.pack("<I", 36 + n) + b"WAVEfmt " + struct.pack("<I", 16) +
            struct.pack("<HHIIHH", 1, ch, rate, rate * ch * bits // 8, ch * bits // 8, bits) +
            b"data" + struct.pack("<I", n) + b"\0" * n)


def test_chunk_durations_add_up():
    """Chunks play back to back. Taking the max would reopen the mic partway
    through the answer, the caller talks over it, and the turn is lost."""
    c = _controller()
    c.note_speaking(_wav(2.0))
    first = c.speaking_until
    c.note_speaking(_wav(3.0), append=True)
    assert c.speaking_until >= first + 2.9


def test_a_single_clip_still_gets_its_handover_pause():
    c = _controller()
    c.note_speaking(_wav(2.0))
    assert c.speaking_until >= time.time() + 2.4


# ── the client must not play them on top of each other ─────────────────────

def test_the_widget_queues_audio():
    from pathlib import Path
    js = _archived_voice_widget()
    assert "audioQueue" in js
    assert "onended" in js, "nothing advances the queue"


def test_the_widget_frees_each_clip():
    """A long call plays many clips; every one leaks without this."""
    from pathlib import Path
    js = _archived_voice_widget()
    assert "revokeObjectURL" in js


def test_hanging_up_drops_queued_audio():
    """Otherwise the assistant keeps talking after the call has ended."""
    from pathlib import Path
    js = _archived_voice_widget()
    stop = js[js.index("function stopVoice"):]
    assert "clearAudioQueue" in stop[:400]


# ── one voice session, however many times you click ────────────────────────

def test_voice_start_is_guarded_before_the_first_await():
    """Reported as the assistant talking over itself in talk mode.

    startVoice checked state.voiceOn, but that is only set AFTER getUserMedia
    and the socket — and a microphone permission prompt sits between them,
    lasting as long as the visitor takes to click. A second click in that
    window sailed past the guard and opened a whole second session: second
    microphone, second socket, second stream of replies. It also burns one of
    the owner's AssemblyAI streaming slots for nothing.
    """
    from pathlib import Path
    js = _archived_voice_widget()
    body = js[js.index("async function startVoice()"):]
    body = body[:body.index("async function beginVoice()")]

    # The flag must be checked AND set before anything can yield.
    assert "state.voiceStarting" in body
    assert body.index("state.voiceStarting = true") < body.index("await")


def test_the_starting_flag_cannot_leak():
    """A flag left set would block every later attempt to talk — trading an
    overlap for a mic button that silently does nothing."""
    from pathlib import Path
    js = _archived_voice_widget()
    body = js[js.index("async function startVoice()"):]
    body = body[:body.index("async function beginVoice()")]
    assert "finally" in body, "the flag is not cleared on every exit path"


def test_hanging_up_clears_it_too():
    from pathlib import Path
    js = _archived_voice_widget()
    stop = js[js.index("function stopVoice"):]
    assert "voiceStarting = false" in stop[:400]


def _archived_voice_widget():
    # The production widget is text-only; preserve rollback-client regression coverage.
    import tarfile
    with tarfile.open('archive/assistant-voice-2026-11-15/source.tar.gz') as archive:
        return archive.extractfile('frontend/public/widget.js').read().decode('utf-8')
