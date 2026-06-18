from app.services import hermes_context


def test_build_context_includes_report_and_user_bundle(monkeypatch):
    monkeypatch.setattr(hermes_context, "get_recent_tasks_for_user",
                        lambda uid, limit=10: [{"task_id": "t1", "status": "failed"}])
    monkeypatch.setattr(hermes_context, "get_user_profile",
                        lambda uid: {"subscription_tier": "free", "free_credits": 0.0})
    report = {
        "user_id": "u1", "category": "transcription",
        "what_doing": "uploading", "what_wrong": "stuck at 50%",
        "what_expected": "a transcript", "page_url": "/processing",
        "client_errors": ["Boom"],
    }
    ctx = hermes_context.build_context(report)
    assert ctx["what_wrong"] == "stuck at 50%"
    assert ctx["recent_tasks"][0]["task_id"] == "t1"
    assert ctx["account_state"]["subscription_tier"] == "free"


def test_data_tools_are_user_scoped(monkeypatch):
    captured = {}
    monkeypatch.setattr(hermes_context, "get_task_for_user",
                        lambda uid, tid: captured.update({"uid": uid, "tid": tid}) or {"task_id": tid})
    tools = hermes_context.build_data_tools("u1")
    result = tools["get_task_detail"]("t9")
    assert captured == {"uid": "u1", "tid": "t9"}
    assert result["task_id"] == "t9"
