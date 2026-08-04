"""Per-user connections to outside systems.

One row per (user, provider). Decryption happens HERE and nowhere else, so
there is a single place to audit for credential handling.

`webhook` is the bring-your-own provider: the customer points us at an n8n /
Make / Zapier endpoint they control, and their workflow answers the assistant's
tool calls. It needs no OAuth, no vendor account, and works with any calendar or
CRM they have already automated.
"""
import logging
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from urllib.parse import urlparse

from app.services.secret_box import decrypt_dict, encrypt_dict

logger = logging.getLogger(__name__)

PROVIDERS = ("webhook", "calcom", "google_calendar")


class ConnectionError_(Exception):
    """Caller-facing connection problem (mapped to 4xx by the route)."""

    def __init__(self, message: str, status_code: int = 400, code: str = "connection_error"):
        super().__init__(message)
        self.status_code = status_code
        self.code = code


def _client():
    from app.services.supabase_client import get_supabase_client
    return get_supabase_client()


# ── Reads ─────────────────────────────────────────────────────────────────

def list_connections(user_id: str) -> List[Dict[str, Any]]:
    """Owner-facing list. NEVER includes secrets — only the label and config."""
    try:
        res = (
            _client().from_("user_connections")
            .select("id, provider, status, account_label, config, last_used_at, last_error, created_at")
            .eq("user_id", user_id)
            .execute()
        )
        return getattr(res, "data", None) or []
    except Exception as e:
        logger.warning(f"[Connections] list failed for {user_id}: {e}")
        return []


def get_connection(user_id: str, provider: str) -> Optional[Dict[str, Any]]:
    """Full row INCLUDING decrypted secrets. Server-side callers only."""
    try:
        res = (
            _client().from_("user_connections").select("*")
            .eq("user_id", user_id).eq("provider", provider)
            .limit(1).execute()
        )
        rows = getattr(res, "data", None) or []
        if not rows:
            return None
        row = rows[0]
        if row.get("status") != "active":
            return None
        row["secrets"] = decrypt_dict(row.get("secret_ciphertext") or "") or {}
        return row
    except Exception as e:
        logger.warning(f"[Connections] fetch failed ({provider}) for {user_id}: {e}")
        return None


def has_connection(user_id: str, provider: str) -> bool:
    """Cheap existence check — drives whether a tool is even OFFERED.

    Deciding availability here rather than in the handler matters: a tool the
    model can see is a tool it will eventually call, and "I tried to check the
    calendar but you haven't connected one" is a worse answer than never
    raising the subject.
    """
    try:
        res = (
            _client().from_("user_connections").select("id")
            .eq("user_id", user_id).eq("provider", provider)
            .eq("status", "active").limit(1).execute()
        )
        return bool(getattr(res, "data", None))
    except Exception:
        return False


# ── Writes ────────────────────────────────────────────────────────────────

def save_webhook_connection(
    user_id: str,
    url: str,
    signing_secret: str = "",
    tools: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Store (or replace) the user's tool webhook.

    The URL is validated as PUBLIC before it is ever stored. We POST to it from
    inside the deployment, so an unchecked value is a straight SSRF into the
    private network or the cloud metadata endpoint.
    """
    from app.services.url_security import validate_public_url, UnsafeURLError

    url = (url or "").strip()
    if not url.startswith("https://"):
        raise ConnectionError_("The webhook URL must start with https://", 400, "bad_url")
    try:
        validate_public_url(url)
    except UnsafeURLError as e:
        raise ConnectionError_(f"That URL isn't reachable from the internet: {e}", 400, "unsafe_url")

    allowed = [t for t in (tools or ["check_availability", "book_appointment"])
               if t in ("check_availability", "book_appointment")]
    if not allowed:
        raise ConnectionError_("Choose at least one action for the webhook to handle.", 400, "no_tools")

    row = {
        "user_id": user_id,
        "provider": "webhook",
        "status": "active",
        "account_label": urlparse(url).netloc or "webhook",
        "secret_ciphertext": encrypt_dict({"url": url, "signing_secret": signing_secret or ""}),
        "config": {"tools": allowed},
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "last_error": None,
    }

    existing = (
        _client().from_("user_connections").select("id")
        .eq("user_id", user_id).eq("provider", "webhook").limit(1).execute()
    )
    if getattr(existing, "data", None):
        res = (
            _client().from_("user_connections").update(row)
            .eq("user_id", user_id).eq("provider", "webhook").execute()
        )
    else:
        res = _client().from_("user_connections").insert(row).execute()

    data = getattr(res, "data", None) or []
    saved = data[0] if data else row
    saved.pop("secret_ciphertext", None)   # never travels back to the browser
    return saved


def _clean_booking_rules(rules: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """Normalise the owner's booking policy — booleans stay booleans, and the
    cutoff is clamped so a typo cannot lock every appointment forever."""
    rules = rules or {}
    out: Dict[str, Any] = {
        key: bool(rules.get(key)) for key in
        ("require_email", "require_phone", "require_service", "require_notes")
    }
    try:
        hours = float(rules.get("change_cutoff_hours") or 0)
    except (TypeError, ValueError):
        hours = 0.0
    # 0 = no cutoff. A week is already generous; beyond that nobody could ever
    # change a booking, which reads as the feature being broken.
    out["change_cutoff_hours"] = max(0.0, min(hours, 168.0))
    return out


def save_calcom_connection(
    user_id: str,
    api_key: str,
    event_type_id: int,
    slots_api_version: str = "",
    bookings_api_version: str = "",
    booking_rules: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Store a Cal.com API key + event type.

    The key is VERIFIED against Cal.com before it is stored, so a typo fails
    here rather than silently inside someone's first real conversation.
    """
    from app.services.voice_tools.providers.calcom import verify_credentials

    api_key = (api_key or "").strip()
    if not api_key:
        raise ConnectionError_("Paste your Cal.com API key.", 400, "no_api_key")
    try:
        event_type_id = int(event_type_id)
    except (TypeError, ValueError):
        raise ConnectionError_("The event type ID must be a number.", 400, "bad_event_type")

    ok, label = verify_credentials(api_key)
    if not ok:
        raise ConnectionError_(label, 400, "calcom_rejected")

    row = {
        "user_id": user_id,
        "provider": "calcom",
        "status": "active",
        "account_label": label,
        "secret_ciphertext": encrypt_dict({"api_key": api_key}),
        "config": {
            "event_type_id": event_type_id,
            # Cal.com's cal-api-version has moved between releases, so it is
            # overridable per connection rather than pinned in code.
            "slots_api_version": slots_api_version or "",
            "bookings_api_version": bookings_api_version or "",
            # What the owner insists on before a booking is taken, plus how
            # close to the appointment it may still be changed. Note that
            # "email or phone" is enforced in calcom._missing_requirements
            # regardless of these — a booking with no contact can never be
            # found again, so it could never be moved or cancelled.
            **_clean_booking_rules(booking_rules),
        },
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "last_error": None,
    }

    existing = (
        _client().from_("user_connections").select("id")
        .eq("user_id", user_id).eq("provider", "calcom").limit(1).execute()
    )
    if getattr(existing, "data", None):
        res = (
            _client().from_("user_connections").update(row)
            .eq("user_id", user_id).eq("provider", "calcom").execute()
        )
    else:
        res = _client().from_("user_connections").insert(row).execute()

    data = getattr(res, "data", None) or []
    saved = data[0] if data else row
    saved.pop("secret_ciphertext", None)
    return saved


def delete_connection(user_id: str, provider: str) -> None:
    (
        _client().from_("user_connections").delete()
        .eq("user_id", user_id).eq("provider", provider).execute()
    )


def mark_used(user_id: str, provider: str, error: Optional[str] = None) -> None:
    """Record the outcome of the last call. Best-effort — bookkeeping must never
    break a live conversation."""
    try:
        (
            _client().from_("user_connections")
            .update({
                "last_used_at": datetime.now(timezone.utc).isoformat(),
                "last_error": (error or "")[:500] or None,
            })
            .eq("user_id", user_id).eq("provider", provider).execute()
        )
    except Exception:
        pass
