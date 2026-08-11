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


def test_interview_prompt_forbids_fabricating_numbers():
    """The interview prompt must explicitly ban inventing metrics not in the KB."""
    system, _ = coach._interview_prompt("What did you achieve?", "ctx", "bg")
    low = system.lower()
    assert "no fabrication" in low or "not invent" in low
    assert "number" in low  # bans inventing numbers/metrics/percentages
    assert "must appear" in low or "verbatim" in low  # must be grounded in the KB


def test_all_modes_forbid_fabrication():
    """Every mode must carry an anti-fabrication guard (interview/sales/discovery)."""
    i_sys, _ = coach._interview_prompt("q", "ctx", "kb")
    s_sys, _ = coach._sales_prompt("q", "ctx", "kb")
    d_sys, _ = coach._discovery_prompt("q", "ctx", "kb")
    for sysprompt in (i_sys, s_sys, d_sys):
        low = sysprompt.lower()
        assert ("never fabricate" in low) or ("do not invent" in low) or ("not invent" in low)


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


# ── Number-grounding guard (anti-fabrication safety net) ────────────


def test_fabricated_numbers_detects_ungrounded():
    kb = "over 4 years of experience; eliminated 10+ hours/week of scheduling"
    ans = "I cut manual work by 80% and reached $8K/month with 1,200 users."
    bad = coach._fabricated_numbers(ans, kb)
    assert "80" in bad and "8" in bad and "1200" in bad
    assert "4" not in bad  # 4 (years) is in the KB → grounded


def test_fabricated_numbers_allows_grounded_and_normalizes_commas():
    kb = "served 1200 users over 4 years"
    ans = "I served 1,200 users in 4 years."  # comma form must match KB '1200'
    assert coach._fabricated_numbers(ans, kb) == []


def test_fabricated_numbers_empty_when_no_numbers():
    assert coach._fabricated_numbers("I build automation systems.", "kb with 5 things") == []


def test_fabricated_numbers_all_bad_when_kb_empty():
    # No KB → nothing to ground against → every number is fabricated.
    assert set(coach._fabricated_numbers("I had 80% growth and 5 clients", "")) == {"80", "5"}


def test_strip_fabricated_removes_only_ungrounded():
    kb = "4 years of experience"
    ans = "In 4 years I grew revenue by 200% across 50 clients."
    out = coach._strip_fabricated_numbers(ans, kb)
    assert "200" not in out and "50" not in out
    assert "4 years" in out  # grounded figure survives
    assert coach._fabricated_numbers(out, kb) == []  # nothing ungrounded left


def test_strip_swaps_change_for_qualitative_word():
    kb = "led a team"
    out = coach._strip_fabricated_numbers("I improved speed by 60%.", kb)
    # The fabricated 60% is SWAPPED for a word, not just deleted.
    assert "60" not in out
    assert "significantly" in out
    assert out.endswith(".")


def test_strip_swaps_count_for_qualitative_word():
    kb = "built a platform"
    out = coach._strip_fabricated_numbers("we hit 200 concurrent sessions", kb)
    assert "200" not in out
    assert "many concurrent sessions" in out  # no glued words


def test_strip_handles_rate_suffix():
    kb = "founder of a SaaS"
    out = coach._strip_fabricated_numbers("we reached $8K/month in revenue", kb)
    assert "8" not in out and "/month" not in out
    assert coach._fabricated_numbers(out, kb) == []


# ── Named-entity grounding ──────────────────────────────────────────


def test_fabricated_entities_catches_invented_names():
    kb = "I built SoundInked using n8n and FastAPI at Dexterous DMCC."
    bad = coach._fabricated_entities("I worked with Salesforce and Acme to win.", kb)
    assert "Salesforce" in bad and "Acme" in bad


def test_fabricated_entities_allows_grounded_names():
    kb = "I built SoundInked using FastAPI and Celery at Dexterous DMCC."
    assert coach._fabricated_entities("At Dexterous I built SoundInked with FastAPI.", kb) == []


def test_fabricated_entities_ignores_sentence_starts():
    kb = "I build scalable systems"
    # 'Building' and 'Scalable' are capitalized for grammar, not names.
    assert coach._fabricated_entities("Building systems is my strength. Scalable ones too.", kb) == []


def test_fabricated_entities_empty_kb_returns_empty():
    assert coach._fabricated_entities("I used Salesforce and Oracle", "") == []


# ── Pitch-opportunity trigger (sales + discovery) ───────────────────


def test_pitch_opportunity_fires_on_buying_signals():
    for t in ["That sounds great", "How do we get started?", "Send me a proposal",
              "makes sense, what's next?", "I love it", "we're very interested",
              "sign me up", "let's proceed", "ready to start",
              # natural variations (adverbs / alternate phrasings)
              "That sounds really great", "I like what I'm hearing",
              "sounds pretty good", "this is exactly what we need",
              "I really like how this works", "makes a lot of sense"]:
        assert coach._is_pitch_opportunity(t), f"should fire: {t}"


def test_pitch_opportunity_quiet_on_fillers():
    for t in ["ok", "I see", "hmm", "right", "good", "cool", "uh huh",
              "that is fine", "alright", "sounds about right"]:
        assert not coach._is_pitch_opportunity(t), f"should stay quiet: {t}"


def test_pitch_triggers_sales_and_discovery_without_question_mark():
    # A buying signal with no '?' must still trigger the coach in both modes.
    assert coach._triggers("that sounds great", "sales")
    assert coach._triggers("that sounds great", "discovery")


def test_pitch_trigger_and_category_agree():
    """Regression: any phrase that tags pitch_opportunity must also TRIGGER the
    coach (one source of truth). Previously the trigger regex and the category
    regex could disagree, so a pitch was tagged but never fired."""
    phrases = ["That sounds really great", "I like what I'm hearing",
               "sounds pretty good", "this is exactly what we need",
               "makes a lot of sense", "how do we get started"]
    for p in phrases:
        for mode in ("sales", "discovery"):
            cat = coach._category_for(mode, p)
            assert coach._triggers(p, mode), f"{mode}: tagged but did not fire: {p}"
            assert cat == "pitch_opportunity", f"{mode}: wrong category for {p}: {cat}"


def test_pitch_opportunity_category_in_sales():
    assert coach._sales_category("that sounds great") == "pitch_opportunity"
    # Objection still wins over a pitch cue (more urgent).
    assert coach._sales_category("that's great but too expensive") == "objection"


def test_pitch_opportunity_category_in_discovery():
    assert coach._discovery_category("how do we get started") == "pitch_opportunity"
    # Doubt still wins over a pitch cue.
    assert coach._discovery_category("sounds great but I'm worried about risk") == "objection"


def test_build_prompt_adds_pitch_nudge_on_buying_signal():
    sys_p, user_p = coach._build_prompt("that sounds great", ["ctx"], "sales", "kb")
    assert "PITCH OPPORTUNITY" in user_p
    assert "next step" in user_p.lower()


def test_build_prompt_no_pitch_nudge_on_objection():
    sys_p, user_p = coach._build_prompt("that's too expensive", ["ctx"], "sales", "kb")
    assert "PITCH OPPORTUNITY" not in user_p


def test_pitch_nudge_not_added_in_interview_mode():
    # Interview mode has no prospect to pitch — nudge must never appear.
    sys_p, user_p = coach._build_prompt("that sounds great", ["ctx"], "interview", "kb")
    assert "PITCH OPPORTUNITY" not in user_p


# ── Grounding includes what was SAID, not just the profile ─────────────────────

import asyncio


def _run_coach(monkeypatch, fake_redis, reply, knowledge, segments):
    """Drive the real maybe_send_coach_suggestion and capture what it pushes.

    Goes through the entry point on purpose: the defect this guards was in what
    the call site passed to the fabrication checks, not in the checks themselves,
    so testing the detectors directly would pass either way.
    """
    sent = {}

    class _WS:
        async def send_json(self, payload):
            sent.update(payload)

    async def _fake_knowledge(profile_id, mode):
        return knowledge

    monkeypatch.setattr(coach, "_get_knowledge", _fake_knowledge)
    monkeypatch.setattr(coach, "_call_ollama_sync", lambda *a, **k: reply)
    asyncio.run(coach.maybe_send_coach_suggestion(
        _WS(), "sess-fab-test", segments, "sales", profile_id="p1"))
    return sent.get("text", "")


_FLEET_KB = "Product: FleetTrack. Starter $49/month. Fuel costs down 18%. 30-day free trial."


def test_a_number_the_customer_said_is_not_mangled(monkeypatch, fake_redis):
    """Found 2026-08-11 probing the sales coach with "Can you do 50% off?".

    The coach answered correctly — "I can't do 50% off, but we can start you with
    a 30-day free trial" — and the guard, grounding only on the knowledge base,
    rewrote it to "I can't do many off...", which the salesperson would then read
    aloud. Refusing a number requires repeating it.
    """
    out = _run_coach(
        monkeypatch, fake_redis,
        "I can't do 50% off, but we can start you with a 30-day free trial.",
        _FLEET_KB, ["Customer: Can you do 50% off if we sign today?"])
    assert "50%" in out, f"the customer's own figure was mangled: {out!r}"
    assert "many" not in out


def test_a_genuinely_invented_number_is_still_stripped(monkeypatch, fake_redis):
    """The relaxation must not blunt the guard: a figure in neither the profile
    nor the conversation is still fabrication."""
    out = _run_coach(
        monkeypatch, fake_redis,
        "We guarantee 99.99% uptime across 4,000 fleets.",
        _FLEET_KB, ["Customer: How reliable is it?"])
    assert "99.99" not in out, f"invented figure survived: {out!r}"
