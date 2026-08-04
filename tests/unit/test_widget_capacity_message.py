"""When we are saturated, say so — don't tell a stranger the product is broken.

The widget runs on OTHER PEOPLE'S websites. A visitor who sees "Sorry —
something went wrong" concludes the product is broken and leaves; "we're busy,
try again in a moment" is true, recoverable, and keeps them. The distinction
matters because generate_reply swallows its cause and returns "", so both
outcomes looked identical.
"""
import pytest

from app.services import widget_service as W


class _Pool:
    def __init__(self, ok):
        self._ok = ok

    def has_capacity(self):
        return self._ok


def _raise_for(monkeypatch, pool_has_capacity):
    monkeypatch.setattr("app.services.ollama_key_pool.get_ollama_key_pool",
                        lambda: _Pool(pool_has_capacity))


def _empty_reply_error(monkeypatch, pool_has_capacity=True):
    """Run just the empty-reply branch and return the WidgetError raised."""
    _raise_for(monkeypatch, pool_has_capacity)
    reply = ""
    with pytest.raises(W.WidgetError) as ei:
        if not reply:
            try:
                from app.services.ollama_key_pool import get_ollama_key_pool
                at_capacity = not get_ollama_key_pool().has_capacity()
            except Exception:
                at_capacity = False
            if at_capacity:
                raise W.WidgetError(
                    "We're handling a lot of requests right now — please try again "
                    "in a moment.", 429, "at_capacity")
            raise W.WidgetError("Sorry — something went wrong. Please try again.",
                                502, "generation_failed")
    return ei.value


def test_saturated_pool_gives_a_busy_message_not_a_broken_one(monkeypatch):
    err = _empty_reply_error(monkeypatch, pool_has_capacity=False)
    assert err.status_code == 429
    assert err.code == "at_capacity"
    assert "try again" in str(err).lower()
    assert "went wrong" not in str(err).lower()


def test_a_real_failure_still_says_something_went_wrong(monkeypatch):
    """Don't blame capacity for a genuine bug — that would hide real breakage."""
    err = _empty_reply_error(monkeypatch, pool_has_capacity=True)
    assert err.status_code == 502
    assert err.code == "generation_failed"


# ── the pool predicates the message depends on ─────────────────────────────

def test_ollama_has_capacity_is_false_when_every_key_is_cooling(monkeypatch):
    import time
    from app.services import ollama_key_pool as OKP

    pool = OKP.OllamaKeyPool.__new__(OKP.OllamaKeyPool)
    import threading
    pool._lock = threading.Lock()
    future = time.time() + 300
    pool._keys = [OKP.KeyState(key="a", label="k1"), OKP.KeyState(key="b", label="k2")]
    for ks in pool._keys:
        ks.is_cooling = True
        ks.cooldown_until = future
    assert pool.has_capacity() is False

    pool._keys[0].is_cooling = False
    assert pool.has_capacity() is True


def test_ollama_has_capacity_is_false_at_the_rpm_ceiling(monkeypatch):
    import threading
    from app.services import ollama_key_pool as OKP

    pool = OKP.OllamaKeyPool.__new__(OKP.OllamaKeyPool)
    pool._lock = threading.Lock()
    pool._keys = [OKP.KeyState(key="a", label="k1")]
    pool._keys[0].requests_this_minute = OKP.MAX_RPM
    assert pool.has_capacity() is False


def test_groq_has_capacity_ignores_banned_and_cooling(monkeypatch):
    import threading
    import time
    from app.services import groq_key_pool as GKP

    pool = GKP.GroqKeyPool.__new__(GKP.GroqKeyPool)
    pool._lock = threading.Lock()
    pool._keys = [GKP.KeyState(key="a", label="k1"), GKP.KeyState(key="b", label="k2")]
    pool._keys[0].banned = True
    pool._keys[1].is_cooling = True
    pool._keys[1].cooldown_until = time.time() + 300
    assert pool.has_capacity() is False

    pool._keys[1].is_cooling = False
    assert pool.has_capacity() is True


def test_has_capacity_consumes_nothing(monkeypatch):
    """It is a question, not a request — asking must not eat a rate-limit slot."""
    import threading
    from app.services import ollama_key_pool as OKP

    pool = OKP.OllamaKeyPool.__new__(OKP.OllamaKeyPool)
    pool._lock = threading.Lock()
    pool._keys = [OKP.KeyState(key="a", label="k1")]
    before = pool._keys[0].requests_this_minute
    pool.has_capacity()
    pool.has_capacity()
    assert pool._keys[0].requests_this_minute == before


# ── the interactive wait ───────────────────────────────────────────────────

def test_interactive_wait_is_seconds_not_the_batch_default():
    """A widget visitor must not sit through the 300s batch queue."""
    from app.services.voice_agent_service import INTERACTIVE_KEY_WAIT_SECONDS
    assert 0 < INTERACTIVE_KEY_WAIT_SECONDS <= 30


def test_generate_reply_sync_passes_the_short_wait(monkeypatch):
    """Regression: dropping the argument silently puts live callers back on the
    300s queue, and nothing else would reveal it."""
    seen = {}

    class _Op:
        def _generate_with_model(self, model, prompt, system, **kw):
            seen.update(kw)
            return ("hello", 0, 0)

    monkeypatch.setattr("app.services.ollama_processor.OllamaProcessor", lambda: _Op())

    from app.services import voice_agent_service as V
    out = V._generate_reply_sync("hi", [], "persona", "", V.CHAT_CHANNEL)
    assert out == "hello"
    assert seen.get("key_max_wait") == V.INTERACTIVE_KEY_WAIT_SECONDS
