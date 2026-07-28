"""Unit tests for TTS Translator (Feature 2).

Covers:
  - orpheus_service.synthesize: model/voice/char-cap, 429 cooldown, errors
  - /process + /translate-text routes: charge TTS_CAPTURE_CREDIT_COST on a
    successful capture only (402 gate up front, no charge on failure)
  - /speak route: charges TTS_PRESS_CREDIT_COST, 402 on insufficient, no
    charge on synth failure
"""
from unittest.mock import MagicMock, patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.services.orpheus_service as orpheus
import app.routes.tts_translator as ttsroute
from app.routes.tts_translator import router as tts_router
from app.middleware.auth import require_auth


# ─────────────────────────── orpheus_service ───────────────────────────

def test_synthesize_empty_raises():
    with pytest.raises(orpheus.OrpheusError):
        orpheus.synthesize("")


def test_synthesize_calls_groq_with_model_and_voice(monkeypatch):
    captured = {}

    class FakeResp:
        def read(self):
            return b"WAVDATA"

    class FakeAudioSpeech:
        def create(self, **kwargs):
            captured.update(kwargs)
            return FakeResp()

    class FakeClient:
        def __init__(self, api_key=None):
            self.audio = MagicMock()
            self.audio.speech = FakeAudioSpeech()

    monkeypatch.setattr(orpheus._pool, "acquire_key", lambda max_wait=30.0: "k1")
    with patch("groq.Groq", FakeClient):
        out = orpheus.synthesize("Hello world", voice="troy")

    assert out == b"WAVDATA"
    assert captured["model"] == orpheus.settings.GROQ_ORPHEUS_MODEL
    assert captured["voice"] == "troy"
    assert captured["input"] == "Hello world"
    assert captured["response_format"] == "wav"


def test_synthesize_truncates_to_max_chars(monkeypatch):
    captured = {}

    class FakeResp:
        def read(self):
            return b"X"

    class FakeClient:
        def __init__(self, api_key=None):
            self.audio = MagicMock()
            self.audio.speech = MagicMock()
            self.audio.speech.create = lambda **kw: (captured.update(kw) or FakeResp())

    monkeypatch.setattr(orpheus._pool, "acquire_key", lambda max_wait=30.0: "k1")
    monkeypatch.setattr(orpheus.settings, "MAX_TTS_CHARS", 10, raising=False)
    with patch("groq.Groq", FakeClient):
        orpheus.synthesize("A" * 50)
    assert len(captured["input"]) == 10


def test_synthesize_reports_429(monkeypatch):
    reported = {}

    class FakeClient:
        def __init__(self, api_key=None):
            self.audio = MagicMock()
            self.audio.speech = MagicMock()
            self.audio.speech.create = MagicMock(side_effect=Exception("429 rate limit exceeded"))

    monkeypatch.setattr(orpheus._pool, "acquire_key", lambda max_wait=30.0: "k1")
    monkeypatch.setattr(orpheus._pool, "report_429",
                        lambda key, cooldown_seconds=60.0: reported.setdefault("k", key))
    # Force pool size to 1 so the retry loop tries exactly the one (mocked) key.
    monkeypatch.setattr(orpheus._pool, "_keys", ["k1"], raising=False)
    with patch("groq.Groq", FakeClient):
        with pytest.raises(orpheus.OrpheusError):
            orpheus.synthesize("hi")
    assert reported.get("k") == "k1"


def test_synthesize_skips_terms_unaccepted_key_and_succeeds(monkeypatch):
    """A key that returns model_terms_required is cooled + skipped; the next
    key succeeds. This is the mixed-pool resilience fix."""
    keys = iter(["bad_key", "good_key"])
    cooled = []

    class FakeResp:
        def read(self):
            return b"GOODWAV"

    class FakeClient:
        def __init__(self, api_key=None):
            self.api_key = api_key
            self.audio = MagicMock()
            self.audio.speech = MagicMock()
            self.audio.speech.create = self._create

        def _create(self, **kwargs):
            if self.api_key == "bad_key":
                raise Exception(
                    "Error code: 400 - {'error': {'code': 'model_terms_required', "
                    "'message': 'requires terms acceptance'}}"
                )
            return FakeResp()

    monkeypatch.setattr(orpheus._pool, "acquire_key", lambda max_wait=30.0: next(keys))
    monkeypatch.setattr(orpheus._pool, "report_429",
                        lambda key, cooldown_seconds=60.0: cooled.append((key, cooldown_seconds)))
    monkeypatch.setattr(orpheus._pool, "_keys", ["bad_key", "good_key"], raising=False)

    with patch("groq.Groq", FakeClient):
        out = orpheus.synthesize("hello")

    assert out == b"GOODWAV"                      # succeeded on the good key
    assert cooled and cooled[0][0] == "bad_key"   # bad key was cooled
    assert cooled[0][1] == 3600.0                 # long cooldown (terms won't self-resolve)




# â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ routes â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€
#
# 2026-07-16 billing redesign: TTS Translator is Creator/Pro (or active
# trial); a capture bills a flat TTS_CAPTURE_CREDIT_COST (1) from the
# trialâ†’subâ†’addon pools, and Speak is INCLUDED (TTS_PRESS_CREDIT_COST=0).

@pytest.fixture
def client():
    app = FastAPI()
    app.dependency_overrides[require_auth] = lambda: {"sub": "u1", "email": "u@x.com"}
    app.include_router(tts_router)
    return TestClient(app)


def _mock_creator_user(monkeypatch, paid=5.0):
    import app.services.user_service as us
    charged = {}
    monkeypatch.setattr(us, "get_user_profile", lambda uid: {"subscription_tier": "creator"})
    monkeypatch.setattr(us, "get_paid_credits", lambda uid: paid)
    monkeypatch.setattr(us, "consume_transcription_credit",
                        lambda uid, amount: charged.update(amt=amount))
    return charged


def _mock_trial_user(monkeypatch, paid=30.0):
    import app.services.user_service as us
    charged = {}
    monkeypatch.setattr(us, "get_user_profile", lambda uid: {
        "subscription_tier": "free", "trial_ends_at": "2999-01-01T00:00:00+00:00",
    })
    monkeypatch.setattr(us, "get_paid_credits", lambda uid: paid)
    monkeypatch.setattr(us, "consume_transcription_credit",
                        lambda uid, amount: charged.update(amt=amount))
    return charged


def test_translate_text_charges_capture_credit(client, monkeypatch):
    """A successful capture (live-WS path) bills TTS_CAPTURE_CREDIT_COST.

    2026-07-28: was OllamaProcessor().translate() (the heavy/batch model);
    the route now calls translator_service._translate_sync — the same light-
    model path the Live Translator uses. Mock moved accordingly.
    """
    import app.services.translator_service as ts
    monkeypatch.setattr(ts, "_translate_sync", lambda text, tgt, src="": "Hola mundo")

    charged = _mock_creator_user(monkeypatch)

    resp = client.post("/api/tts-translator/translate-text",
                       json={"text": "Hello world", "target_language": "Spanish"})
    assert resp.status_code == 200, resp.text
    assert resp.json()["translated_text"] == "Hola mundo"
    assert charged["amt"] == ttsroute.settings.TTS_CAPTURE_CREDIT_COST


def test_translate_text_passes_source_lang_through(client, monkeypatch):
    """source_lang from the request reaches _translate_sync — the accuracy
    half of the 2026-07-28 fix: a directed prompt instead of an ambiguous one."""
    import app.services.translator_service as ts
    captured = {}
    def fake(text, tgt, src=""):
        captured.update(text=text, tgt=tgt, src=src)
        return "Hola mundo"
    monkeypatch.setattr(ts, "_translate_sync", fake)
    _mock_creator_user(monkeypatch)

    resp = client.post("/api/tts-translator/translate-text",
                       json={"text": "Hello world", "target_language": "Spanish",
                             "source_lang": "English"})
    assert resp.status_code == 200
    assert captured == {"text": "Hello world", "tgt": "Spanish", "src": "English"}


def test_translate_text_trial_user_allowed(client, monkeypatch):
    """Active-trial users get the full feature (trial pool pays)."""
    import app.services.translator_service as ts
    monkeypatch.setattr(ts, "_translate_sync", lambda text, tgt, src="": "Hola")

    charged = _mock_trial_user(monkeypatch)

    resp = client.post("/api/tts-translator/translate-text",
                       json={"text": "Hi", "target_language": "Spanish"})
    assert resp.status_code == 200
    assert charged["amt"] == ttsroute.settings.TTS_CAPTURE_CREDIT_COST


def test_translate_text_free_user_tier_locked_403(client, monkeypatch):
    """Post-trial free user is tier-locked â€” 403, no translate call."""
    import app.services.user_service as us
    monkeypatch.setattr(us, "get_user_profile", lambda uid: {"subscription_tier": "free"})
    monkeypatch.setattr(us, "get_paid_credits", lambda uid: 99.0)

    import app.services.translator_service as ts
    monkeypatch.setattr(ts, "_translate_sync",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not translate")))

    resp = client.post("/api/tts-translator/translate-text",
                       json={"text": "Hi", "target_language": "Spanish"})
    assert resp.status_code == 403


def test_translate_text_starter_user_tier_locked_403(client, monkeypatch):
    """Starter does NOT include the TTS Translator (Creator upsell)."""
    import app.services.user_service as us
    monkeypatch.setattr(us, "get_user_profile", lambda uid: {"subscription_tier": "starter"})
    monkeypatch.setattr(us, "get_paid_credits", lambda uid: 99.0)

    resp = client.post("/api/tts-translator/translate-text",
                       json={"text": "Hi", "target_language": "Spanish"})
    assert resp.status_code == 403


def test_translate_text_insufficient_credits_402(client, monkeypatch):
    """Creator with an empty wallet: gated 402 before any work."""
    import app.services.user_service as us
    monkeypatch.setattr(us, "get_user_profile", lambda uid: {"subscription_tier": "creator"})
    monkeypatch.setattr(us, "get_paid_credits", lambda uid: 0.0)

    import app.services.translator_service as ts
    monkeypatch.setattr(ts, "_translate_sync",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not translate")))

    resp = client.post("/api/tts-translator/translate-text",
                       json={"text": "Hi", "target_language": "Spanish"})
    assert resp.status_code == 402


def test_translate_text_no_charge_on_failure(client, monkeypatch):
    """A failed translation never bills."""
    import app.services.translator_service as ts
    def boom(text, tgt, src=""):
        raise RuntimeError("ollama down")
    monkeypatch.setattr(ts, "_translate_sync", boom)

    charged = _mock_creator_user(monkeypatch)

    resp = client.post("/api/tts-translator/translate-text",
                       json={"text": "Hi", "target_language": "Spanish"})
    assert resp.status_code == 500
    assert "amt" not in charged


def test_translate_text_no_charge_on_empty_translation(client, monkeypatch):
    """_translate_sync never raises on its own failures — it swallows and
    returns "". That must still be treated as a failed capture: no charge,
    no 200 with an empty translated_text."""
    import app.services.translator_service as ts
    monkeypatch.setattr(ts, "_translate_sync", lambda text, tgt, src="": "")

    charged = _mock_creator_user(monkeypatch)

    resp = client.post("/api/tts-translator/translate-text",
                       json={"text": "Hi", "target_language": "Spanish"})
    assert resp.status_code == 500
    assert "amt" not in charged


def test_translate_text_requires_fields(client, monkeypatch):
    _mock_creator_user(monkeypatch)
    # Missing target_language â†’ 422 validation.
    resp = client.post("/api/tts-translator/translate-text", json={"text": "Hi"})
    assert resp.status_code == 422
    # Empty text â†’ 422.
    resp2 = client.post("/api/tts-translator/translate-text",
                        json={"text": "", "target_language": "Spanish"})
    assert resp2.status_code == 422


def test_process_transcribes_translates_and_charges(client, monkeypatch):
    # Whisper returns segments; language detect + translate mocked.
    fake_whisper = MagicMock()
    fake_whisper.transcribe_audio.return_value = [{"text": "Hola"}, {"text": "mundo"}]

    import app.services.groq_whisper as gw
    monkeypatch.setattr(gw, "GroqWhisperService", lambda: fake_whisper)

    import app.services.synthesis_service as ss
    monkeypatch.setattr(ss, "detect_transcript_language",
                        lambda t: {"language": "Spanish", "code": "es"})

    # 2026-07-28: was OllamaProcessor().translate() (heavy/batch model) — see
    # translate-text above for why. /process ALSO now feeds the Whisper-
    # detected source language into the light-model call for a directed
    # prompt, which this test pins via the captured `src` argument.
    import app.services.translator_service as ts
    captured = {}
    def fake_translate(text, tgt, src=""):
        captured.update(text=text, tgt=tgt, src=src)
        return "Hello world"
    monkeypatch.setattr(ts, "_translate_sync", fake_translate)

    charged = _mock_creator_user(monkeypatch)

    resp = client.post(
        "/api/tts-translator/process",
        files={"file": ("clip.webm", b"fakeaudiobytes", "audio/webm")},
        data={"target_language": "English"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["source_text"] == "Hola mundo"
    assert body["translated_text"] == "Hello world"
    assert body["source_language"] == "Spanish"
    assert body["target_language"] == "English"
    assert charged["amt"] == ttsroute.settings.TTS_CAPTURE_CREDIT_COST
    assert captured == {"text": "Hola mundo", "tgt": "English", "src": "Spanish"}


def test_process_no_charge_on_empty_translation(client, monkeypatch):
    """Same swallow-vs-bill guard as translate-text: an empty translation
    from _translate_sync must not be billed or returned as a 200."""
    fake_whisper = MagicMock()
    fake_whisper.transcribe_audio.return_value = [{"text": "Hola"}]
    import app.services.groq_whisper as gw
    monkeypatch.setattr(gw, "GroqWhisperService", lambda: fake_whisper)

    import app.services.synthesis_service as ss
    monkeypatch.setattr(ss, "detect_transcript_language",
                        lambda t: {"language": "Spanish", "code": "es"})

    import app.services.translator_service as ts
    monkeypatch.setattr(ts, "_translate_sync", lambda text, tgt, src="": "")

    charged = _mock_creator_user(monkeypatch)

    resp = client.post(
        "/api/tts-translator/process",
        files={"file": ("clip.webm", b"fakeaudiobytes", "audio/webm")},
        data={"target_language": "English"},
    )
    assert resp.status_code == 500
    assert "amt" not in charged


def test_process_free_user_tier_locked_403(client, monkeypatch):
    import app.services.user_service as us
    monkeypatch.setattr(us, "get_user_profile", lambda uid: {"subscription_tier": "free"})
    monkeypatch.setattr(us, "get_paid_credits", lambda uid: 99.0)

    resp = client.post(
        "/api/tts-translator/process",
        files={"file": ("clip.webm", b"bytes", "audio/webm")},
        data={"target_language": "English"},
    )
    assert resp.status_code == 403


def test_process_insufficient_credits_402(client, monkeypatch):
    import app.services.user_service as us
    monkeypatch.setattr(us, "get_user_profile", lambda uid: {"subscription_tier": "creator"})
    monkeypatch.setattr(us, "get_paid_credits", lambda uid: 0.0)

    resp = client.post(
        "/api/tts-translator/process",
        files={"file": ("clip.webm", b"bytes", "audio/webm")},
        data={"target_language": "English"},
    )
    assert resp.status_code == 402


def test_process_empty_audio_400(client, monkeypatch):
    _mock_creator_user(monkeypatch)
    resp = client.post(
        "/api/tts-translator/process",
        files={"file": ("clip.webm", b"", "audio/webm")},
        data={"target_language": "English"},
    )
    assert resp.status_code == 400


def test_process_no_speech_422_no_charge(client, monkeypatch):
    fake_whisper = MagicMock()
    fake_whisper.transcribe_audio.return_value = []  # nothing transcribed
    import app.services.groq_whisper as gw
    monkeypatch.setattr(gw, "GroqWhisperService", lambda: fake_whisper)

    charged = _mock_creator_user(monkeypatch)

    resp = client.post(
        "/api/tts-translator/process",
        files={"file": ("clip.webm", b"bytes", "audio/webm")},
        data={"target_language": "English"},
    )
    assert resp.status_code == 422
    assert "amt" not in charged  # failed capture never bills


def test_speak_is_included_no_charge(client, monkeypatch):
    """2026-07-16: Speak is included in the capture credit â€” playback bills 0."""
    charged = _mock_creator_user(monkeypatch, paid=0.0)  # even an empty wallet
    import app.services.orpheus_service as osvc
    monkeypatch.setattr(osvc, "synthesize", lambda text, voice=None: b"WAV")

    resp = client.post("/api/tts-translator/speak", json={"text": "Hello"})
    assert resp.status_code == 200
    assert resp.content == b"WAV"
    assert resp.headers["content-type"] == "audio/wav"
    assert "amt" not in charged  # no per-press charge while cost is 0


def test_speak_free_user_tier_locked_403(client, monkeypatch):
    import app.services.user_service as us
    monkeypatch.setattr(us, "get_user_profile", lambda uid: {"subscription_tier": "free"})
    monkeypatch.setattr(us, "get_paid_credits", lambda uid: 99.0)
    import app.services.orpheus_service as osvc
    monkeypatch.setattr(osvc, "synthesize",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not synth")))

    resp = client.post("/api/tts-translator/speak", json={"text": "Hello"})
    assert resp.status_code == 403


def test_speak_press_cost_env_reenables_billing(client, monkeypatch):
    """The kill-switch: TTS_PRESS_CREDIT_COST > 0 restores the per-press charge."""
    charged = _mock_creator_user(monkeypatch, paid=5.0)
    monkeypatch.setattr(ttsroute.settings, "TTS_PRESS_CREDIT_COST", 0.5, raising=False)
    import app.services.orpheus_service as osvc
    monkeypatch.setattr(osvc, "synthesize", lambda text, voice=None: b"WAV")

    resp = client.post("/api/tts-translator/speak", json={"text": "Hello"})
    assert resp.status_code == 200
    assert charged["amt"] == 0.5


def test_speak_no_synth_on_failure_returns_502(client, monkeypatch):
    charged = _mock_creator_user(monkeypatch)
    import app.services.orpheus_service as osvc

    def boom(text, voice=None):
        raise osvc.OrpheusError("synth failed")
    monkeypatch.setattr(osvc, "synthesize", boom)

    resp = client.post("/api/tts-translator/speak", json={"text": "Hello"})
    assert resp.status_code == 502
    assert "amt" not in charged  # never billed on failure


def test_speak_passes_selected_voice_through(client, monkeypatch):
    """Voice picker (2026-07-08): a valid voice reaches synthesize()."""
    captured = {}
    _mock_creator_user(monkeypatch)
    import app.services.orpheus_service as osvc
    monkeypatch.setattr(osvc, "synthesize",
                        lambda text, voice=None: captured.update(voice=voice) or b"WAV")

    resp = client.post("/api/tts-translator/speak", json={"text": "Hello", "voice": "Autumn"})
    assert resp.status_code == 200
    assert captured["voice"] == "autumn"  # normalized lowercase


def test_speak_unknown_voice_422_never_bills(client, monkeypatch):
    charged = _mock_creator_user(monkeypatch)
    import app.services.orpheus_service as osvc
    monkeypatch.setattr(osvc, "synthesize",
                        lambda *a, **k: (_ for _ in ()).throw(AssertionError("should not synth")))

    resp = client.post("/api/tts-translator/speak", json={"text": "Hello", "voice": "gollum"})
    assert resp.status_code == 422
    assert "amt" not in charged


def test_orpheus_voice_allowlist_matches_groq_lineup():
    from app.services.orpheus_service import ORPHEUS_VOICES
    assert set(ORPHEUS_VOICES) == {"autumn", "diana", "hannah", "austin", "daniel", "troy"}

