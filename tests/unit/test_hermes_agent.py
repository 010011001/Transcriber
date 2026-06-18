import json
import hermes


def make_chat_fn(responses):
    calls = {"n": 0}

    def chat_fn(model, messages, keypool):
        i = calls["n"]
        calls["n"] += 1
        return responses[min(i, len(responses) - 1)]

    chat_fn.calls = calls
    return chat_fn


def test_single_pass_returns_findings(monkeypatch):
    monkeypatch.setenv("HERMES_OLLAMA_KEY_1", "k1")
    final = {"content": json.dumps({
        "category": "transcription", "severity": "high",
        "root_cause": "file too big", "suggestion": "raise limit", "summary": "stuck upload",
    })}
    chat_fn = make_chat_fn([final])
    out = hermes.analyze({"what_wrong": "stuck"}, {}, chat_fn=chat_fn)
    assert out["severity"] == "high"
    assert out["root_cause"] == "file too big"
    assert chat_fn.calls["n"] == 1


def test_respects_max_steps(monkeypatch):
    monkeypatch.setenv("HERMES_OLLAMA_KEY_1", "k1")
    tool_req = {"content": '{"action": "get_task_detail", "task_id": "t1"}', "wants_tool": True}
    chat_fn = make_chat_fn([tool_req])
    tools = {"get_task_detail": lambda tid: {"task_id": tid, "status": "failed"}}
    out = hermes.analyze({"what_wrong": "x"}, tools, chat_fn=chat_fn)
    assert out["severity"] in ("low", "medium", "high", "critical")
    assert chat_fn.calls["n"] <= 3  # max_steps(2) + safety


def test_llm_failure_returns_degraded(monkeypatch):
    monkeypatch.setenv("HERMES_OLLAMA_KEY_1", "k1")

    def boom(model, messages, keypool):
        raise RuntimeError("ollama down")

    out = hermes.analyze({"what_wrong": "x"}, {}, chat_fn=boom)
    assert out["severity"]  # degraded default present
    assert out["root_cause"]  # non-empty explanation
