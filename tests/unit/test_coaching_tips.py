import json

import pytest

import app.services.coaching_tips_service as cts


@pytest.fixture
def tips_redis(fake_redis, monkeypatch):
    """Reuse the shared in-memory redis, and also patch the name imported
    into coaching_tips_service so get_tips/_store_tips hit the same fake."""
    monkeypatch.setattr(cts, "get_redis_client", lambda: fake_redis)
    return fake_redis


# ── get_tips (Task 2) ───────────────────────────────────────────────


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


# ── _store_tips / _load_sources (Task 3) ────────────────────────────


def test_store_tips_writes_json(tips_redis):
    cts._store_tips("interview", ["Be specific", "Use real numbers"])
    raw = tips_redis.get("coaching:tips:interview")
    assert json.loads(raw) == ["Be specific", "Use real numbers"]


def test_store_tips_skips_empty(tips_redis):
    tips_redis.set("coaching:tips:interview", json.dumps(["existing"]))
    cts._store_tips("interview", [])  # must NOT overwrite
    assert json.loads(tips_redis.get("coaching:tips:interview")) == ["existing"]


def test_load_sources_returns_dict():
    src = cts._load_sources()
    assert set(src.keys()) == {"interview", "sales", "discovery"}
    assert all(isinstance(v, list) for v in src.values())


# ── _distill (Task 4) ───────────────────────────────────────────────


def test_distill_parses_numbered_lines(tips_redis, monkeypatch):
    class FakeProc:
        def _generate_with_model(self, model, prompt, system=None, num_predict=4096, temperature=0.7):
            return ("1. Mirror their exact words\n2. Quantify the value\n3. Ask for the next step", 10, 20)
    monkeypatch.setattr(cts, "OllamaProcessor", lambda: FakeProc())
    tips = cts._distill("sales", "some transcript text long enough to pass the minimum length check")
    assert tips == ["Mirror their exact words", "Quantify the value", "Ask for the next step"]


def test_distill_empty_transcript_returns_empty(tips_redis):
    assert cts._distill("sales", "   ") == []


def test_distill_caps_tip_count(tips_redis, monkeypatch):
    lines = "\n".join(f"{i}. Tip number {i}" for i in range(1, 30))
    class FakeProc:
        def _generate_with_model(self, *a, **k):
            return (lines, 10, 20)
    monkeypatch.setattr(cts, "OllamaProcessor", lambda: FakeProc())
    tips = cts._distill("interview", "transcript text long enough to clear the minimum")
    assert len(tips) <= cts.MAX_TIPS
