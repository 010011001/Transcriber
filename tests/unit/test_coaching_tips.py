import json

import pytest

import app.services.coaching_tips_service as cts


@pytest.fixture
def tips_redis(fake_redis, monkeypatch):
    """Reuse the shared in-memory redis, and also patch the name imported
    into coaching_tips_service so get_tips/_store_tips hit the same fake."""
    monkeypatch.setattr(cts, "get_redis_client", lambda: fake_redis)
    return fake_redis


# ── get_tips (live read path) ───────────────────────────────────────


def test_get_tips_returns_empty_on_miss(tips_redis):
    assert cts.get_tips("interview") == []


def test_get_tips_returns_cached_list(tips_redis):
    tips_redis.set("coaching:tips:sales", json.dumps(["Mirror their words", "Quantify value"]))
    assert cts.get_tips("sales") == ["Mirror their words", "Quantify value"]


def test_get_tips_invalid_category_returns_empty(tips_redis):
    assert cts.get_tips("nonsense") == []


def test_get_tips_swallows_bad_json(tips_redis):
    tips_redis.set("coaching:tips:discovery", "{not json")
    assert cts.get_tips("discovery") == []


# ── _store_tips ─────────────────────────────────────────────────────


def test_store_tips_writes_json(tips_redis):
    cts._store_tips("interview", ["Be specific", "Use real numbers"])
    raw = tips_redis.get("coaching:tips:interview")
    assert json.loads(raw) == ["Be specific", "Use real numbers"]


def test_store_tips_skips_empty(tips_redis):
    tips_redis.set("coaching:tips:interview", json.dumps(["existing"]))
    cts._store_tips("interview", [])  # must NOT overwrite
    assert json.loads(tips_redis.get("coaching:tips:interview")) == ["existing"]


# ── _merge_tips (accumulate, dedupe, cap) ───────────────────────────


def test_merge_keeps_existing_first_and_adds_new():
    assert cts._merge_tips(["A", "B"], ["C", "D"]) == ["A", "B", "C", "D"]


def test_merge_dedupes_case_insensitively():
    assert cts._merge_tips(["Ask for the next step"], ["ask for the next step", "New tip"]) == [
        "Ask for the next step", "New tip"
    ]


def test_merge_caps_at_max_tips():
    existing = [f"tip {i}" for i in range(cts.MAX_TIPS)]
    merged = cts._merge_tips(existing, ["brand new tip"])
    assert len(merged) == cts.MAX_TIPS
    # Existing kept first → the new one is dropped past the cap.
    assert merged == existing


def test_merge_skips_blanks():
    assert cts._merge_tips(["A"], ["", "   ", "B"]) == ["A", "B"]


# ── watermark ───────────────────────────────────────────────────────


def test_watermark_roundtrip(tips_redis):
    assert cts._get_watermark() == ""
    cts._set_watermark("2026-06-21T06:00:00+00:00")
    assert cts._get_watermark() == "2026-06-21T06:00:00+00:00"


def test_set_watermark_ignores_empty(tips_redis):
    cts._set_watermark("2026-06-20T00:00:00Z")
    cts._set_watermark("")  # no-op
    assert cts._get_watermark() == "2026-06-20T00:00:00Z"


# ── _classify ───────────────────────────────────────────────────────


def test_classify_returns_valid_category(tips_redis, monkeypatch):
    monkeypatch.setattr(cts, "_hermes_chat", lambda *a, **k: "sales")
    assert cts._classify("a transcript long enough to clear the minimum length check") == "sales"


def test_classify_none_returns_empty(tips_redis, monkeypatch):
    monkeypatch.setattr(cts, "_hermes_chat", lambda *a, **k: "none")
    assert cts._classify("a transcript long enough to clear the minimum length check") == ""


def test_classify_short_transcript_returns_empty(tips_redis):
    assert cts._classify("too short") == ""


def test_classify_garbage_output_returns_empty(tips_redis, monkeypatch):
    monkeypatch.setattr(cts, "_hermes_chat", lambda *a, **k: "I think this is about marketing maybe")
    # No valid category keyword anywhere in the output.
    assert cts._classify("a transcript long enough to clear the minimum length check") == ""


def test_classify_handles_reasoning_preamble(tips_redis, monkeypatch):
    # Reasoning model emits thinking, then the answer last → take the LAST match.
    monkeypatch.setattr(
        cts, "_hermes_chat",
        lambda *a, **k: "Let me think... could be sales or discovery. Final answer: discovery",
    )
    assert cts._classify("a transcript long enough to clear the minimum length check") == "discovery"


def test_classify_failure_returns_empty(tips_redis, monkeypatch):
    def boom(*a, **k):
        raise RuntimeError("ollama down")
    monkeypatch.setattr(cts, "_hermes_chat", boom)
    assert cts._classify("a transcript long enough to clear the minimum length check") == ""


# ── _distill ────────────────────────────────────────────────────────


def test_distill_parses_numbered_lines(tips_redis, monkeypatch):
    monkeypatch.setattr(
        cts, "_hermes_chat",
        lambda *a, **k: "1. Mirror their exact words\n2. Quantify the value\n3. Ask for the next step",
    )
    tips = cts._distill("sales", "some transcript text long enough to pass the minimum length check")
    assert tips == ["Mirror their exact words", "Quantify the value", "Ask for the next step"]


def test_distill_empty_transcript_returns_empty(tips_redis):
    assert cts._distill("sales", "   ") == []


def test_distill_caps_tip_count(tips_redis, monkeypatch):
    lines = "\n".join(f"{i}. Tip number {i}" for i in range(1, 30))
    monkeypatch.setattr(cts, "_hermes_chat", lambda *a, **k: lines)
    tips = cts._distill("interview", "transcript text long enough to clear the minimum")
    assert len(tips) <= cts.MAX_TIPS


# ── refresh_all (end-to-end with fakes) ─────────────────────────────


def test_refresh_all_nothing_new_reports_and_returns_zero(tips_redis, monkeypatch):
    monkeypatch.setattr(cts, "_fetch_new_cache_rows", lambda wm: [])
    sent = {}
    monkeypatch.setattr(cts, "_send_report", lambda s: sent.update(s))
    out = cts.refresh_all()
    assert out["new_rows"] == 0
    assert sent["new_rows"] == 0  # report was sent even on a quiet day


def test_refresh_all_adds_new_tips_and_advances_watermark(tips_redis, monkeypatch):
    rows = [
        {"source_url": "vid1", "transcript": "x" * 200, "content_type": "interview",
         "created_at": "2026-06-21T05:00:00+00:00"},
        {"source_url": "vid2", "transcript": "y" * 200, "content_type": "sales",
         "created_at": "2026-06-21T06:00:00+00:00"},
    ]
    monkeypatch.setattr(cts, "_fetch_new_cache_rows", lambda wm: rows)
    # Classify maps by the content_type hint embedded in the prompt.
    monkeypatch.setattr(cts, "_classify", lambda t, ct="": ct if ct in cts.VALID_CATEGORIES else "")
    monkeypatch.setattr(cts, "_distill", lambda cat, t: [f"{cat} tip 1", f"{cat} tip 2"])
    reports = {}
    monkeypatch.setattr(cts, "_send_report", lambda s: reports.update(s))

    out = cts.refresh_all()

    assert out["added"]["interview"] == 2
    assert out["added"]["sales"] == 2
    assert cts.get_tips("interview") == ["interview tip 1", "interview tip 2"]
    # Watermark advanced to the newest row's created_at.
    assert cts._get_watermark() == "2026-06-21T06:00:00+00:00"
    assert reports["new_rows"] == 2


def test_refresh_all_counts_uncategorized(tips_redis, monkeypatch):
    rows = [{"source_url": "v", "transcript": "z" * 200, "content_type": "podcast",
             "created_at": "2026-06-21T05:00:00+00:00"}]
    monkeypatch.setattr(cts, "_fetch_new_cache_rows", lambda wm: rows)
    monkeypatch.setattr(cts, "_classify", lambda t, ct="": "")  # not relevant
    monkeypatch.setattr(cts, "_send_report", lambda s: None)
    out = cts.refresh_all()
    assert out["uncategorized"] == 1
    assert sum(out["added"].values()) == 0


def test_refresh_all_merges_with_existing(tips_redis, monkeypatch):
    tips_redis.set("coaching:tips:sales", json.dumps(["old sales tip"]))
    rows = [{"source_url": "v", "transcript": "q" * 200, "content_type": "sales",
             "created_at": "2026-06-21T05:00:00+00:00"}]
    monkeypatch.setattr(cts, "_fetch_new_cache_rows", lambda wm: rows)
    monkeypatch.setattr(cts, "_classify", lambda t, ct="": "sales")
    monkeypatch.setattr(cts, "_distill", lambda cat, t: ["fresh sales tip"])
    monkeypatch.setattr(cts, "_send_report", lambda s: None)
    cts.refresh_all()
    assert cts.get_tips("sales") == ["old sales tip", "fresh sales tip"]
