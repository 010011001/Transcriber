"""Unit tests for the Voice Agent service (Feature 3).

Covers the PURE orchestration logic:
  - build_prompt: persona injection + rolling history + English/spoken guidance
  - generate_reply: routes to the heavy model, strips wrapping, never raises
  - get_persona: empty when no profile
Plus the 'voice' profile mode is accepted by the assistant ProfileCreate model.
"""
import asyncio
import pytest

import app.services.voice_agent_service as va


def _run(coro):
    return asyncio.run(coro)


# ── build_prompt ────────────────────────────────────────────────────

def test_build_prompt_includes_persona():
    system, user = va.build_prompt("Hello", [], "I am a friendly sales coach named Max.")
    assert "sales coach named Max" in system
    assert "ONLY these" in system  # anti-fabrication guardrail
    assert "User just said: Hello" in user


def test_build_prompt_english_and_spoken_guidance():
    system, _ = va.build_prompt("hi", [], "")
    assert "ENGLISH" in system
    # No markdown/lists since it's read aloud.
    assert "read aloud" in system or "spoken" in system


def test_build_prompt_includes_recent_history_only():
    history = [{"role": "user", "text": f"msg{i}"} for i in range(20)]
    _, user = va.build_prompt("now", history, "")
    # Only the last MAX_HISTORY_TURNS are included.
    assert "msg19" in user
    assert "msg0" not in user


def test_build_prompt_no_history_no_conversation_block():
    _, user = va.build_prompt("first thing", [], "")
    assert "Conversation so far" not in user


# ── generate_reply ──────────────────────────────────────────────────

def test_generate_reply_uses_voice_agent_model(monkeypatch):
    captured = {}

    class FakeOP:
        def _generate_with_model(self, model, prompt, system, num_predict=200, temperature=0.6):
            captured["model"] = model
            return ('"Sure, happy to help!"', 0, 0)

    import app.services.ollama_processor as op_mod
    monkeypatch.setattr(op_mod, "OllamaProcessor", FakeOP, raising=False)

    out = _run(va.generate_reply("Can you help?", [], "persona"))
    # Wrapping quotes stripped.
    assert out == "Sure, happy to help!"
    assert captured["model"] == va.settings.VOICE_AGENT_MODEL


def test_generate_reply_empty_input_returns_empty():
    assert _run(va.generate_reply("   ", [], "persona")) == ""


def test_generate_reply_never_raises(monkeypatch):
    class BoomOP:
        def _generate_with_model(self, *a, **k):
            raise RuntimeError("ollama down")

    import app.services.ollama_processor as op_mod
    monkeypatch.setattr(op_mod, "OllamaProcessor", BoomOP, raising=False)

    # Swallows the error and returns "".
    assert _run(va.generate_reply("Hello", [], "persona")) == ""


# ── get_persona ─────────────────────────────────────────────────────

def test_get_persona_empty_without_profile():
    assert _run(va.get_persona(None)) == ""


def test_get_persona_fetches_and_labels_voice_sections(monkeypatch):
    from unittest.mock import MagicMock
    fake = MagicMock()
    fake.from_.return_value = fake
    for m in ("select", "eq", "in_", "order"):
        getattr(fake, m).return_value = fake
    # Rows come back out of order — get_persona should reorder by VOICE_SECTIONS
    # and render friendly labels.
    fake.execute.return_value = MagicMock(data=[
        {"section": "voice_instructions", "content": "Be concise and polite.", "sort_order": 0},
        {"section": "voice_role", "content": "You are a dental clinic receptionist.", "sort_order": 0},
    ])
    import app.services.supabase_client as sc
    monkeypatch.setattr(sc, "get_supabase_client", lambda: fake)

    out = _run(va.get_persona("profile-123"))
    assert "dental clinic receptionist" in out
    assert "Be concise and polite." in out
    # Friendly labels (not raw section keys).
    assert "Role / Persona:" in out
    assert "Instructions:" in out
    assert "voice_role" not in out  # raw key must NOT leak into the prompt
    # Role must be ordered before Instructions (canonical VOICE_SECTIONS order).
    assert out.index("Role / Persona:") < out.index("Instructions:")


def test_voice_sections_are_purpose_built():
    """VOICE_SECTIONS should be the agent-persona set, not interview fields."""
    assert va.VOICE_SECTIONS == [
        "voice_role", "voice_instructions", "voice_knowledge",
        "voice_greeting", "voice_guardrails",
    ]
    assert "about_me" not in va.VOICE_SECTIONS


def test_voice_sections_validate_in_knowledge_model():
    from app.routes.assistant import KnowledgeCreate
    for s in ("voice_role", "voice_instructions", "voice_knowledge",
              "voice_greeting", "voice_guardrails"):
        k = KnowledgeCreate(section=s, content="x")
        assert k.section == s


def test_empty_content_section_skipped(monkeypatch):
    from unittest.mock import MagicMock
    fake = MagicMock()
    fake.from_.return_value = fake
    for m in ("select", "eq", "in_", "order"):
        getattr(fake, m).return_value = fake
    fake.execute.return_value = MagicMock(data=[
        {"section": "voice_role", "content": "Receptionist.", "sort_order": 0},
        {"section": "voice_greeting", "content": "   ", "sort_order": 0},  # blank -> skipped
    ])
    import app.services.supabase_client as sc
    monkeypatch.setattr(sc, "get_supabase_client", lambda: fake)
    out = _run(va.get_persona("p"))
    assert "Receptionist." in out
    assert "Greeting:" not in out  # blank section omitted


# ── 'voice' profile mode accepted ───────────────────────────────────

def test_voice_mode_accepted_by_profile_model():
    from app.routes.assistant import ProfileCreate, VALID_MODES
    assert "voice" in VALID_MODES
    p = ProfileCreate(mode="voice", name="My Voice Persona")
    assert p.mode == "voice"


def test_invalid_mode_rejected():
    from app.routes.assistant import ProfileCreate
    from pydantic import ValidationError
    with pytest.raises(ValidationError):
        ProfileCreate(mode="translator", name="x")  # translator is live-only, not a profile mode
