"""Outbound webhook delivery service."""
import hashlib
import hmac
import json
import logging
import time
from typing import Any, Dict, Optional

import httpx

from app.config import settings

logger = logging.getLogger(__name__)

WEBHOOK_TIMEOUT_SECONDS = 10
WEBHOOK_MAX_RETRIES = 3
WEBHOOK_RETRY_DELAYS = [1, 3, 5]  # seconds between retries


def _sign_payload(payload_bytes: bytes, secret: str) -> str:
    """Generate HMAC-SHA256 signature for webhook payload."""
    return hmac.new(
        secret.encode(),
        payload_bytes,
        hashlib.sha256
    ).hexdigest()


def _get_user_webhook_config(user_id: str) -> Optional[Dict[str, Any]]:
    """Fetch webhook config for a user from user_webhooks table."""
    try:
        from app.services.supabase_client import get_supabase_client
        client = get_supabase_client()
        result = client.table("user_webhooks").select(
            "webhook_url, webhook_transcript_enabled, webhook_live_enabled, "
            "webhook_voice_chat_enabled"
        ).eq("user_id", user_id).limit(1).execute()

        if result.data:
            return result.data[0]
        return None
    except Exception as e:
        logger.warning(f"Failed to fetch webhook config for user {user_id}: {e}")
        return None


def _may_receive_webhooks(user_id: str) -> bool:
    """Does this account still hold API access (Creator/Pro/active trial)?

    Webhooks are a developer feature sold with API access, and the plan gate
    has to live HERE as well as on the config route: the config row survives a
    downgrade (nothing deletes it), so a lapsed subscriber's URL is still on
    file. Without this check their pipeline kept receiving events forever —
    verified on production 2026-08-01, deliveries fired identically before and
    after the plan lapsed. Reuses Service.API_ACCESS so the delivery gate can
    never drift from the /settings/webhook gate.

    Fails CLOSED on an unreadable profile: a delivery skipped in error is
    recoverable, a paid feature handed out for free is not.
    """
    try:
        from app.services.access_control import can_access, Service
        from app.services.user_service import get_user_profile
        return can_access(get_user_profile(user_id), Service.API_ACCESS)
    except Exception as e:  # noqa: BLE001
        logger.warning(f"Webhook access check failed for user {user_id}: {e}")
        return False


def deliver_webhook(
    user_id: str,
    event: str,
    payload: Dict[str, Any],
) -> bool:
    """
    Deliver a webhook to the user's configured URL.

    event must be one of:
        transcription.completed
        transcription.failed
        live.saved
        voice_chat.saved

    Returns True if delivery succeeded, False otherwise.
    Silently no-ops if webhook is not configured, disabled for this event, or
    the account no longer holds API access.
    """
    config = _get_user_webhook_config(user_id)
    if not config:
        return False

    webhook_url = config.get("webhook_url")
    if not webhook_url:
        return False

    # Plan gate BEFORE any outbound work — checked only once a URL is actually
    # configured, so the overwhelmingly common case (no webhook at all) still
    # costs zero extra profile reads.
    if not _may_receive_webhooks(user_id):
        logger.info(
            f"Webhook skipped — user {user_id} no longer has API access "
            f"(event={event}). Webhooks require Creator, Pro, or an active trial."
        )
        return False

    # SSRF guard: never POST to an internal/non-public address even if the user
    # configured one (localhost, private ranges, cloud metadata endpoint, etc.).
    from app.services.url_security import validate_public_url, UnsafeURLError
    try:
        validate_public_url(webhook_url)
    except UnsafeURLError as e:
        logger.warning(f"Blocked webhook to unsafe URL for user {user_id}: {e}")
        return False

    # Check event-specific toggle
    if event in ("transcription.completed", "transcription.failed"):
        if not config.get("webhook_transcript_enabled", False):
            logger.debug(f"Webhook disabled for transcript events — user {user_id}")
            return False

    elif event == "live.saved":
        if not config.get("webhook_live_enabled", False):
            logger.debug(f"Webhook disabled for live events — user {user_id}")
            return False

    elif event == "voice_chat.saved":
        # Its OWN toggle rather than riding on webhook_transcript_enabled: a
        # user piping file transcriptions into n8n must not silently start
        # receiving every website chat as well.
        if not config.get("webhook_voice_chat_enabled", False):
            logger.debug(f"Webhook disabled for Voice/Chat AI events — user {user_id}")
            return False

    # Build payload
    full_payload = {
        "event": event,
        "timestamp": time.time(),
        **payload,
    }
    payload_bytes = json.dumps(full_payload, ensure_ascii=False).encode("utf-8")

    signature = _sign_payload(payload_bytes, settings.WEBHOOK_SIGNING_SECRET)

    headers = {
        "Content-Type": "application/json",
        "X-SoundInked-Event": event,
        "X-SoundInked-Signature": f"sha256={signature}",
        "X-SoundInked-Timestamp": str(int(time.time())),
        "User-Agent": "SoundInked-Webhook/1.0",
    }

    # Deliver with retries
    for attempt, delay in enumerate(WEBHOOK_RETRY_DELAYS, start=1):
        try:
            with httpx.Client(timeout=WEBHOOK_TIMEOUT_SECONDS) as client:
                response = client.post(
                    webhook_url,
                    content=payload_bytes,
                    headers=headers,
                )

            if response.status_code < 300:
                logger.info(
                    f"Webhook delivered — event={event} user={user_id} "
                    f"url={webhook_url} status={response.status_code} "
                    f"attempt={attempt}"
                )
                return True
            else:
                logger.warning(
                    f"Webhook failed — event={event} user={user_id} "
                    f"status={response.status_code} attempt={attempt}/{WEBHOOK_MAX_RETRIES}"
                )

        except httpx.TimeoutException:
            logger.warning(
                f"Webhook timeout — event={event} user={user_id} "
                f"attempt={attempt}/{WEBHOOK_MAX_RETRIES}"
            )
        except Exception as e:
            logger.warning(
                f"Webhook error — event={event} user={user_id} "
                f"error={e} attempt={attempt}/{WEBHOOK_MAX_RETRIES}"
            )

        if attempt < WEBHOOK_MAX_RETRIES:
            time.sleep(delay)

    logger.error(
        f"Webhook delivery failed after {WEBHOOK_MAX_RETRIES} attempts — "
        f"event={event} user={user_id} url={webhook_url}"
    )
    return False
