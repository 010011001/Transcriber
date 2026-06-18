from unittest.mock import patch, MagicMock
from hermes.sentry import alerting
from hermes.sentry.checks import Incident


def test_send_incident_posts_to_telegram():
    inc = Incident("c1", "infra", "critical", "Public endpoint unhealthy", "502 on api", {})
    fake = MagicMock(status_code=200)
    with patch("hermes.sentry.alerting.settings") as s, \
         patch("hermes.sentry.alerting.httpx.post", return_value=fake) as post:
        s.TELEGRAM_BOT_TOKEN = "t"
        s.TELEGRAM_ADMIN_CHAT_ID = "9"
        alerting.send_incident(inc, "Likely nginx upstream stale. Check api container.", [])
        body = post.call_args.kwargs["json"]
        assert "Public endpoint unhealthy" in body["text"]
        assert "nginx upstream" in body["text"]
        assert str(body["chat_id"]) == "9"


def test_send_digest_skips_when_empty():
    with patch("hermes.sentry.alerting.httpx.post") as post:
        alerting.send_digest([])
        post.assert_not_called()
