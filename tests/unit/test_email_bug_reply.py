import asyncio
from unittest.mock import AsyncMock, patch
from app.services import email_service


def test_send_bug_reply_email_posts_to_resend():
    with patch("app.services.email_service.httpx.AsyncClient") as MockClient:
        instance = MockClient.return_value.__aenter__.return_value
        instance.post = AsyncMock(return_value=type("R", (), {"status_code": 200})())
        ok = asyncio.run(email_service.send_bug_reply_email("u@x.com", "We raised your limit."))
        assert ok is True
        args, kwargs = instance.post.call_args
        body = kwargs.get("json") or {}
        assert body.get("subject") == "Update on your SoundInked report"
        assert "u@x.com" in (body.get("to") or [])
        assert "We raised your limit." in body.get("html", "")
