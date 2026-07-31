"""VAD endpointing for the Groq-Whisper Voice AI STT.

These pin the behaviour that makes the engine safe to swap in: a turn ends on
a pause (not a clock), silence alone never reaches Whisper, blips are dropped,
and a caller who never pauses is still cut eventually.
"""
import asyncio
import struct

import app.services.voice_agent_whisper_stt as vs
from app.services.voice_agent_whisper_stt import VoiceAgentWhisperSTT, _BYTES_PER_SEC


def run(coro):
    return asyncio.run(coro)


def _silence(ms):
    return b"\x00" * int(_BYTES_PER_SEC * ms / 1000)


def _speech(ms):
    """Loud alternating samples — both real webrtcvad and the energy fallback
    classify this as speech."""
    n = int(vs.SAMPLE_RATE * ms / 1000)
    return struct.pack("<%dh" % n, *[(9000 if i % 2 else -9000) for i in range(n)])


def _engine(monkeypatch, transcript="hello there"):
    """Engine with the network stubbed out; records what reached Whisper."""
    calls = {"pcm": [], "finals": []}

    def fake_transcribe(self, pcm):
        calls["pcm"].append(pcm)
        return transcript

    monkeypatch.setattr(VoiceAgentWhisperSTT, "_transcribe", fake_transcribe)
    eng = VoiceAgentWhisperSTT(
        on_partial=lambda t: None,
        on_final=lambda t, s, e: calls["finals"].append((t, s, e)),
        on_error=lambda m: None,
    )
    # Force the deterministic energy path so the result does not depend on
    # whether the native webrtcvad wheel is present in this environment.
    eng._vad._vad = None
    return eng, calls


async def _settle():
    """Let the transcription task scheduled by _cut_turn actually run."""
    for _ in range(12):
        await asyncio.sleep(0)


def test_turn_ends_on_pause_not_on_a_clock(monkeypatch):
    eng, calls = _engine(monkeypatch)

    async def scenario():
        await eng.connect()
        await eng.send_audio(_speech(600))
        await _settle()
        assert calls["finals"] == [], "must not fire while the caller is still talking"

        # Just under the endpoint threshold — still their turn.
        await eng.send_audio(_silence(vs.VAD_ENDPOINT_MS - 200))
        await _settle()
        assert calls["finals"] == []

        # Cross the threshold: turn ends.
        await eng.send_audio(_silence(300))
        await _settle()
        assert len(calls["finals"]) == 1
        assert calls["finals"][0][0] == "hello there"

    run(scenario())


def test_pure_silence_never_reaches_whisper(monkeypatch):
    """Whisper's documented failure mode on silence is inventing text, so a
    buffer with no speech in it must never be sent."""
    eng, calls = _engine(monkeypatch)

    async def scenario():
        await eng.connect()
        for _ in range(10):
            await eng.send_audio(_silence(500))
        await _settle()

    run(scenario())
    assert calls["pcm"] == []
    assert calls["finals"] == []


def test_silence_only_buffer_does_not_grow_without_bound(monkeypatch):
    """A caller who leaves the mic open in a quiet room must not grow the
    buffer for the length of the session."""
    eng, _ = _engine(monkeypatch)

    async def scenario():
        await eng.connect()
        for _ in range(20):
            await eng.send_audio(_silence(1000))

    run(scenario())
    assert len(eng._buf) <= _BYTES_PER_SEC, "silence buffer should be trimmed"


def test_short_blip_is_dropped(monkeypatch):
    """A cough or a mic click is not a turn."""
    eng, calls = _engine(monkeypatch)

    async def scenario():
        await eng.connect()
        await eng.send_audio(_speech(120))       # under MIN_SPEECH_MS
        await eng.send_audio(_silence(vs.VAD_ENDPOINT_MS + 200))
        await _settle()

    run(scenario())
    assert calls["pcm"] == []
    assert calls["finals"] == []


def test_endless_speech_is_force_cut(monkeypatch):
    """Safety valve for a caller who never pauses."""
    monkeypatch.setattr(vs, "MAX_UTTERANCE_SECONDS", 2.0)
    eng, calls = _engine(monkeypatch)

    async def scenario():
        await eng.connect()
        for _ in range(6):
            await eng.send_audio(_speech(500))   # 3s of unbroken speech
        await _settle()

    run(scenario())
    assert len(calls["finals"]) >= 1, "must cut rather than buffer forever"


def test_empty_transcript_does_not_emit_a_turn(monkeypatch):
    eng, calls = _engine(monkeypatch, transcript="   ")

    async def scenario():
        await eng.connect()
        await eng.send_audio(_speech(600))
        await eng.send_audio(_silence(vs.VAD_ENDPOINT_MS + 200))
        await _settle()

    run(scenario())
    assert calls["finals"] == []


def test_transcription_failure_never_kills_the_session(monkeypatch):
    def boom(self, pcm):
        raise RuntimeError("groq exploded")

    monkeypatch.setattr(VoiceAgentWhisperSTT, "_transcribe", boom)
    eng = VoiceAgentWhisperSTT(
        on_partial=lambda t: None, on_final=lambda *a: None, on_error=lambda m: None,
    )
    eng._vad._vad = None

    async def scenario():
        await eng.connect()
        await eng.send_audio(_speech(600))
        await eng.send_audio(_silence(vs.VAD_ENDPOINT_MS + 200))
        await _settle()
        await eng.terminate()        # must not raise

    run(scenario())


def test_terminate_flushes_speech_with_no_trailing_silence(monkeypatch):
    """A caller whose last words arrive with no pause after them still gets
    that turn — drain_final_turn feeds silence first, this is the backstop."""
    eng, calls = _engine(monkeypatch)

    async def scenario():
        await eng.connect()
        await eng.send_audio(_speech(800))
        await eng.terminate()

    run(scenario())
    assert len(calls["finals"]) == 1


def test_matches_the_assemblyai_surface():
    """voice_agent.py holds either engine behind the same names — a rename on
    one side must fail here rather than at runtime in a live call."""
    from app.services.assemblyai_service import AssemblyAIRealtimeSession
    for name in ("connect", "send_audio", "terminate"):
        assert hasattr(VoiceAgentWhisperSTT, name)
        assert hasattr(AssemblyAIRealtimeSession, name)


def test_default_model_is_large_v3_not_turbo():
    """Benchmarked on 120 turn-length LibriSpeech utterances: large-v3 97.89%
    vs turbo 97.46%, and turbo's errors skew toward dropping whole clauses —
    which makes a voice agent answer a question the caller never asked."""
    eng = VoiceAgentWhisperSTT(
        on_partial=lambda t: None, on_final=lambda *a: None, on_error=lambda m: None,
    )
    assert eng._model == "whisper-large-v3"
