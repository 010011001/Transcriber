from unittest.mock import patch, MagicMock
from app.services import telegram_service


def test_format_report_text_includes_key_fields():
    report = {"user_email": "u@x.com", "category": "transcription",
              "page_url": "/processing", "what_doing": "uploading", "what_wrong": "stuck"}
    findings = {"severity": "high", "root_cause": "too big", "suggestion": "raise limit",
                "summary": "stuck upload"}
    text = telegram_service.format_report_text(report, findings)
    assert "u@x.com" in text
    assert "high" in text.lower()
    assert "too big" in text


def test_send_report_posts_and_returns_message_id():
    report = {"id": "r1", "user_email": "u@x.com", "category": "ui",
              "page_url": "/", "what_doing": "x", "what_wrong": "y"}
    findings = {"severity": "low", "root_cause": "c", "suggestion": "s", "summary": "m"}
    fake_resp = MagicMock(status_code=200)
    fake_resp.json.return_value = {"ok": True, "result": {"message_id": 4242}}
    with patch("app.services.telegram_service.settings") as s, \
         patch("app.services.telegram_service.httpx.post", return_value=fake_resp) as post:
        s.TELEGRAM_BOT_TOKEN = "tok"
        s.TELEGRAM_ADMIN_CHAT_ID = "999"
        mid = telegram_service.send_report(report, findings)
        assert mid == 4242
        url = post.call_args[0][0]
        assert "sendMessage" in url
