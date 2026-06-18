"""One-off: register the Telegram webhook with the secret token.

IMPORTANT: pass the API host, NOT the frontend host. On soundinked.com the
`/telegram/webhook` path hits the SPA fallback and returns HTML, so Telegram
callbacks never reach the API. Use api.soundinked.com.

Usage:
    ./venv/bin/python scripts/register_telegram_webhook.py https://api.soundinked.com
"""
import sys
import httpx
from app.config import settings


def main(base_url: str) -> None:
    url = f"https://api.telegram.org/bot{settings.TELEGRAM_BOT_TOKEN}/setWebhook"
    resp = httpx.post(url, json={
        "url": f"{base_url.rstrip('/')}/telegram/webhook",
        "secret_token": settings.TELEGRAM_WEBHOOK_SECRET,
        "allowed_updates": ["callback_query", "message"],
    }, timeout=15)
    print(resp.status_code, resp.text)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        print("Usage: register_telegram_webhook.py <https-base-url>")
        sys.exit(1)
    main(sys.argv[1])
