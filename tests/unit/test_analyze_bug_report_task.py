from unittest.mock import MagicMock, patch
from app.worker import tasks


def test_analyze_updates_row_and_sends_telegram():
    report = {"id": "r1", "user_id": "u1", "user_email": "u@x.com",
              "category": "transcription", "what_doing": "x", "what_wrong": "y",
              "client_errors": [], "screenshot_path": None}
    fake_supabase = MagicMock()
    sel = fake_supabase.table.return_value.select.return_value.eq.return_value
    sel.execute.return_value = MagicMock(data=[report])
    findings = {"category": "transcription", "severity": "high", "root_cause": "c",
                "suggestion": "s", "summary": "m", "episode_id": "ep1", "used_followup": False}

    with patch.object(tasks, "get_supabase_client", return_value=fake_supabase), \
         patch.object(tasks, "build_context", return_value={"what_wrong": "y"}), \
         patch.object(tasks, "build_data_tools", return_value={}), \
         patch.object(tasks, "hermes_analyze", return_value=findings), \
         patch.object(tasks, "read_screenshot", return_value=None), \
         patch.object(tasks, "send_report", return_value=4242) as send:
        tasks._run_analyze_bug_report("r1")

    send.assert_called_once()
    update_calls = [c for c in fake_supabase.table.return_value.update.call_args_list]
    statuses = [c.args[0].get("status") for c in update_calls if c.args]
    assert "analyzed" in statuses
