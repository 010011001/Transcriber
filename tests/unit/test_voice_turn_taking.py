"""The mic must stay shut until the agent has finished SPEAKING.

Reported: "user should only be able to speak once the Voice AI finishes to
speak, not when the transcript is showing." Both layers were wrong â€” _reply()
returns as soon as the audio is dispatched, so the server flipped to LISTENING
while several seconds of speech were still coming out of the speakers. The user
could talk over the agent, and the mic re-transcribed the agent's own voice
back into the conversation.
"""
import asyncio
import time

import pytest

from app.routes import voice_agent as VA


class _Controller:
    """Just the bits await_playback touches."""
    def __init__(self, speaking_until):
        self.speaking_until = speaking_until

    await_playback = VA.VoiceTurnController.await_playback


def _run(coro):
    return asyncio.new_event_loop().run_until_complete(coro)


def test_it_waits_out_the_remaining_playback():
    c = _Controller(time.time() + 0.4)
    t0 = time.time()
    _run(c.await_playback())
    waited = time.time() - t0
    assert waited >= 0.3, f"returned after {waited:.2f}s â€” the mic reopened mid-reply"


def test_it_returns_immediately_once_playback_is_done():
    """No dead air after the agent stops â€” the pause should feel natural."""
    c = _Controller(time.time() - 5)
    t0 = time.time()
    _run(c.await_playback())
    assert time.time() - t0 < 0.1


def test_a_nonsense_duration_cannot_wedge_the_conversation():
    """A corrupt WAV header once computed ~89000 seconds. Without the cap that
    locks the mic for a day; a stuck conversation is worse than an early mic."""
    c = _Controller(time.time() + 89_000)
    assert VA.MAX_PLAYBACK_WAIT_SEC <= 60

    slept = {}

    async def _fake_sleep(sec):
        slept["sec"] = sec

    orig = asyncio.sleep
    asyncio.sleep = _fake_sleep
    try:
        _run(c.await_playback())
    finally:
        asyncio.sleep = orig

    assert slept["sec"] == VA.MAX_PLAYBACK_WAIT_SEC


def test_speaking_until_covers_the_whole_clip_plus_transport():
    """The wait is only correct if speaking_until is derived from the real WAV
    duration â€” the server holds the bytes, so nothing is guessed."""
    ctrl = VA.VoiceTurnController.__new__(VA.VoiceTurnController)
    ctrl.speaking_until = 0.0
    ctrl.last_heard = time.time()
    ctrl.idle_nudges = 0

    # 1 second of 16kHz mono PCM16 in a WAV container.
    import struct
    frames = 16000
    data = b"\x00\x00" * frames
    wav = (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " +
           struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16) +
           b"data" + struct.pack("<I", len(data)) + data)

    before = time.time()
    duration = ctrl.note_speaking(wav)
    assert 0.9 < duration < 1.1, f"WAV duration read as {duration}s"
    assert ctrl.speaking_until >= before + duration, \
        "speaking_until must cover the clip itself"
    assert ctrl.speaking_until > before + duration, \
        "â€¦plus an allowance for the hop to the browser"


def test_note_speaking_never_shortens_an_existing_window():
    """Two clips back to back must extend the lock, not reset it to the
    shorter one."""
    ctrl = VA.VoiceTurnController.__new__(VA.VoiceTurnController)
    ctrl.speaking_until = time.time() + 100
    ctrl.last_heard = time.time()
    ctrl.idle_nudges = 0

    import struct
    data = b"\x00\x00" * 1600          # 0.1s
    wav = (b"RIFF" + struct.pack("<I", 36 + len(data)) + b"WAVEfmt " +
           struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16) +
           b"data" + struct.pack("<I", len(data)) + data)

    ctrl.note_speaking(wav)
    assert ctrl.speaking_until > time.time() + 90


def test_the_turn_loop_awaits_playback_before_reopening_the_mic():
    """Guards the ORDER: await_playback must run before state flips to
    LISTENING. Reversing them silently restores the original bug."""
    import inspect
    src = inspect.getsource(VA.VoiceTurnController.handle_turn)
    assert "await_playback" in src, "the turn loop no longer waits for playback"
    assert src.index("await_playback") < src.index("TurnState.LISTENING"), \
        "mic reopens BEFORE playback finishes â€” the reported bug"
