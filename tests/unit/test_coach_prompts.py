import app.services.coach_service as coach


def test_anti_ai_block_present_in_interview_prompt():
    system, _ = coach._interview_prompt("Tell me about yourself", "ctx", "bg")
    assert "Furthermore" in coach._ANTI_AI_TELLS  # sanity on the constant
    assert "real person" in system.lower() or "human" in system.lower()


def test_anti_ai_block_present_in_sales_and_discovery_prompts():
    s_sys, _ = coach._sales_prompt("how much is it?", "ctx", "kb")
    d_sys, _ = coach._discovery_prompt("we need help", "ctx", "kb")
    # The anti-AI tell phrasing is appended to both system prompts.
    assert "chatbot" in s_sys.lower()
    assert "chatbot" in d_sys.lower()


def test_format_tips_block_empty_returns_empty_string():
    assert coach._format_tips_block([]) == ""


def test_format_tips_block_renders_tips():
    block = coach._format_tips_block(["Mirror their words", "Quantify value"])
    assert "Mirror their words" in block
    assert "Quantify value" in block
    # Tips are framed as style guidance, not facts
    assert "technique" in block.lower() or "style" in block.lower()


def test_build_prompt_includes_tips_when_present(monkeypatch):
    monkeypatch.setattr(coach, "get_tips", lambda mode: ["Mirror their words"])
    system, _ = coach._build_prompt("Why should we hire you?", ["ctx"], "interview", "bg")
    assert "Mirror their words" in system


def test_build_prompt_omits_tips_block_when_absent(monkeypatch):
    monkeypatch.setattr(coach, "get_tips", lambda mode: [])
    system, _ = coach._build_prompt("Why should we hire you?", ["ctx"], "interview", "bg")
    assert "Technique reminders" not in system
