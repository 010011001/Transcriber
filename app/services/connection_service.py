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

PROVIDERS = ("webhook", "calcom", "google_calendar", "facebook")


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


def _assert_event_type_bookable(api_key: str, event_type_id: int) -> None:
    """Refuse an event type this key cannot actually book.

    Verifying the KEY was never enough. A valid key with a stale event type id
    saves cleanly, shows a green connection, and then 404s on every lookup
    inside a live conversation with a real visitor — the assistant says it
    can't check the calendar and the owner has no idea why. That is exactly
    what happened when event type 2193571 was deleted and recreated: the id
    silently became a number Cal.com had never heard of.

    Only rejects when Cal.com successfully told us the id is absent. If we
    could not ask at all, the save PROCEEDS — a Cal.com outage must not become
    "you cannot connect your calendar".
    """
    from app.services.voice_tools.providers.calcom import list_event_types

    available = list_event_types(api_key)
    if available is None:
        logger.warning("[Connections] could not list Cal.com event types; "
                       "saving %s unverified", event_type_id)
        return
    if any(t["id"] == event_type_id for t in available):
        return

    if available:
        choices = ", ".join(
            f"{t['id']} ({t['title']})" for t in available[:6]
        )
        message = (
            f"Cal.com has no event type {event_type_id} on this account. "
            f"Available: {choices}."
        )
    else:
        message = (
            "This Cal.com account has no event types yet. Create one in Cal.com "
            "first, then connect."
        )
    raise ConnectionError_(message, 400, "event_type_not_found")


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
    from app.services.voice_tools.providers.calcom import (
        verify_credentials, fetch_schedule_timezone,
    )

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

    _assert_event_type_bookable(api_key, event_type_id)

    # Cal.com already knows this business's timezone — asking the owner to type
    # it in a second place would only give the two a way to drift. Recorded
    # against profiles, and on the config as well so the settings page can show
    # what Cal.com currently says next to what SoundInked is using: drift then
    # becomes something you can see rather than something you find out about
    # from a customer who arrived at the wrong hour.
    schedule_tz = fetch_schedule_timezone(api_key)
    if schedule_tz:
        from app.services import timezone_service as tzs
        tzs.record_timezone(user_id, schedule_tz, tzs.SOURCE_CALCOM)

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
            # What Cal.com's schedule said at connect time. Kept even when it
            # did not win precedence, so the UI can show "your calendar says
            # X, SoundInked is using Y" instead of hiding the disagreement.
            "schedule_timezone": schedule_tz or "",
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


def update_calcom_settings(
    user_id: str,
    event_type_id: Optional[int] = None,
    slots_api_version: Optional[str] = None,
    bookings_api_version: Optional[str] = None,
    booking_rules: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Change a connected account's settings WITHOUT re-pasting the API key.

    Until this existed, every settings change meant disconnecting and
    reconnecting, which made a one-number fix feel like a migration and meant
    booking was dead in between. The stored key is reused and never leaves the
    server, so the browser is not asked for a credential it should not be
    holding again.

    Only the fields passed are touched; the rest of the config survives.
    """
    conn = get_connection(user_id, "calcom")
    if not conn:
        raise ConnectionError_("Cal.com isn't connected.", 404, "not_connected")

    api_key = (conn.get("secrets") or {}).get("api_key") or ""
    config = dict(conn.get("config") or {})

    if event_type_id is not None:
        try:
            event_type_id = int(event_type_id)
        except (TypeError, ValueError):
            raise ConnectionError_("The event type ID must be a number.", 400, "bad_event_type")
        if api_key:
            _assert_event_type_bookable(api_key, event_type_id)
        config["event_type_id"] = event_type_id

    if slots_api_version is not None:
        config["slots_api_version"] = slots_api_version or ""
    if bookings_api_version is not None:
        config["bookings_api_version"] = bookings_api_version or ""
    if booking_rules is not None:
        # MERGE onto what is stored, never replace. _clean_booking_rules fills
        # every field it knows about, so handing it a partial dict would
        # silently switch off requirements the owner never touched — they'd
        # change the cutoff and quietly stop collecting email addresses.
        merged = {
            key: config.get(key)
            for key in ("require_email", "require_phone", "require_service",
                        "require_notes", "change_cutoff_hours")
            if key in config
        }
        merged.update(booking_rules)
        config.update(_clean_booking_rules(merged))

    res = (
        _client().from_("user_connections")
        .update({
            "config": config,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "last_error": None,
        })
        .eq("user_id", user_id).eq("provider", "calcom").execute()
    )
    data = getattr(res, "data", None) or []
    saved = data[0] if data else {"provider": "calcom", "config": config}
    saved.pop("secret_ciphertext", None)
    return saved


# ── Facebook Pages ────────────────────────────────────────────────────────
# Two stores on purpose. The ROUTING row lives in messenger_pages, because an
# inbound webhook carries only a Page id and has to find the owner from it on
# every message — that needs a unique index, which a JSON blob cannot be. The
# TOKENS live here in the encrypted connection alongside every other secret,
# keyed by Page, because one account may connect several Pages and each has a
# token of its own.

def save_facebook_app(user_id: str, app_id: str, app_secret: str,
                      verify_token: str) -> Dict[str, Any]:
    """Store a customer's OWN Facebook app, and mint their webhook path.

    App Review is only needed to message Pages you do not own. A customer's own
    app messaging their own Page needs none of it, so this is the route that
    works today — the bring-your-own-app sibling of the bring-your-own-webhook
    connector.

    The slug is generated once and never regenerated on re-save: it is pasted
    into their Facebook app's settings, and changing it would silently detach a
    working webhook with nothing anywhere reporting a problem.
    """
    import secrets as _secrets

    app_id = (app_id or "").strip()
    app_secret = (app_secret or "").strip()
    verify_token = (verify_token or "").strip()

    if not app_id:
        raise ConnectionError_("App ID is required.", 400, "missing_app_id")
    if not app_id.isdigit():
        raise ConnectionError_("That App ID doesn't look right — it should be all digits.",
                               400, "bad_app_id")

    existing = get_connection(user_id, "facebook")
    secrets_blob: Dict[str, Any] = {}
    config: Dict[str, Any] = {}
    if existing:
        try:
            secrets_blob = decrypt_dict(existing["secret_ciphertext"]) or {}
        except Exception as e:
            logger.warning(f"[Connections] could not read existing FB secrets: {e}")
        config = dict(existing.get("config") or {})

    # A BLANK FIELD MEANS "LEAVE THIS ONE ALONE". A saved App Secret never
    # travels back to the browser, so demanding it again made changing the
    # Verify Token on its own impossible — the save was refused before it left
    # the page, and Facebook went on checking against a token the dashboard had
    # already replaced on screen. Nothing reported that anywhere.
    app_secret = app_secret or (secrets_blob.get("app_secret") or "")
    verify_token = verify_token or (secrets_blob.get("verify_token") or "")

    # WE ISSUE THIS, the customer does not invent it. Meta does not care what
    # the value is, only that both sides hold the same one — so a string
    # somebody has to think up is pure opportunity for the two copies to
    # disagree, with Meta reporting the mismatch as the same unhelpful sentence
    # it reports everything else as. A value that can only be copied cannot be
    # mistyped into a different one.
    if not verify_token:
        verify_token = _secrets.token_urlsafe(24)

    # Checked here, not on the request model: a Field(...) rejection is a 422
    # whose detail is a list, which the dashboard cannot read, so the real
    # reason never reaches the person who can fix it.
    if not app_secret:
        raise ConnectionError_("App Secret is required — it's under App Settings → "
                               "Basic in your Facebook app.", 400, "missing_app_secret")
    if len(app_secret) < 16:
        raise ConnectionError_("That App Secret looks too short — copy the whole value.",
                               400, "bad_app_secret")
    # No "missing verify token" branch: a blank one is issued above, never
    # refused. The length check still applies to a value supplied through the
    # API, which remains allowed for anyone who wants to choose their own.
    if len(verify_token) < 8:
        raise ConnectionError_(
            f"The Verify Token needs at least 8 characters — yours is {len(verify_token)}. "
            "It's a shared password between Facebook and us, so make it long.",
            400, "weak_verify_token")

    secrets_blob["app_secret"] = app_secret
    secrets_blob["verify_token"] = verify_token
    secrets_blob.setdefault("pages", {})
    config["app_id"] = app_id
    # Keep any slug already handed out — see the docstring.
    config.setdefault("webhook_slug", _secrets.token_urlsafe(24))

    row = {
        "user_id": user_id,
        "provider": "facebook",
        "status": "active",
        "account_label": existing.get("account_label") if existing else f"App {app_id}",
        "secret_ciphertext": encrypt_dict(secrets_blob),
        "config": config,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "last_error": None,
    }
    if existing:
        (_client().from_("user_connections").update(row)
         .eq("user_id", user_id).eq("provider", "facebook").execute())
    else:
        _client().from_("user_connections").insert(row).execute()

    logger.info(f"[Connections] facebook app {app_id} saved for {user_id}")
    return {"app_id": app_id, "webhook_slug": config["webhook_slug"]}


def facebook_app_by_slug(slug: str) -> Optional[Dict[str, Any]]:
    """Whose app is this webhook path? Returns the decrypted credentials.

    The ONLY way an inbound webhook is authenticated, so it runs before the
    request body is read at all.
    """
    if not slug:
        return None
    try:
        rows = (_client().from_("user_connections")
                .select("*").eq("provider", "facebook")
                .eq("config->>webhook_slug", slug).limit(1).execute().data) or []
        if not rows:
            return None
        row = rows[0]
        secrets_blob = decrypt_dict(row.get("secret_ciphertext") or "") or {}
        return {
            "user_id": row["user_id"],
            "app_id": (row.get("config") or {}).get("app_id") or "",
            "app_secret": secrets_blob.get("app_secret") or "",
            "verify_token": secrets_blob.get("verify_token") or "",
        }
    except Exception as e:
        logger.warning(f"[Connections] slug lookup failed: {e}")
        return None


def facebook_app_for_user(user_id: str) -> Dict[str, Any]:
    """What the owner's settings screen shows. Never returns the App Secret.

    The Verify Token IS returned, and the difference is deliberate. The App
    Secret signs every inbound payload, so anyone holding it can make a Page
    say anything — it must never leave the server. The Verify Token only gates
    Meta's one-time setup handshake and grants nothing on its own; the owner
    has to read it to paste it into their own Facebook app, so hiding it would
    mean asking them to invent one instead, which is what produced two copies
    that silently disagreed.
    """
    conn = get_connection(user_id, "facebook")
    if not conn:
        return {}
    config = conn.get("config") or {}
    secrets_blob = conn.get("secrets") or {}
    return {
        "app_id": config.get("app_id") or "",
        "webhook_slug": config.get("webhook_slug") or "",
        "verify_token": secrets_blob.get("verify_token") or "",
        "has_secret": bool(secrets_blob.get("app_secret")),
        "has_verify_token": bool(secrets_blob.get("verify_token")),
    }


def regenerate_verify_token(user_id: str) -> str:
    """Issue a fresh Verify Token, keeping everything else untouched.

    Whatever is in Facebook stops matching the moment this runs, so the caller
    must tell the owner to paste the new value over there. Kept separate from
    save_facebook_app so rotating cannot be a side effect of editing something
    else.
    """
    import secrets as _secrets

    conn = get_connection(user_id, "facebook")
    if not conn:
        raise ConnectionError_("Save your Facebook app details first.",
                               400, "no_facebook_app")
    try:
        secrets_blob = decrypt_dict(conn["secret_ciphertext"]) or {}
    except Exception as e:
        logger.warning(f"[Connections] could not read existing FB secrets: {e}")
        raise ConnectionError_("Could not read your saved app details.",
                               500, "unreadable_secrets")

    token = _secrets.token_urlsafe(24)
    secrets_blob["verify_token"] = token
    (_client().from_("user_connections")
     .update({"secret_ciphertext": encrypt_dict(secrets_blob),
              "updated_at": datetime.now(timezone.utc).isoformat()})
     .eq("user_id", user_id).eq("provider", "facebook").execute())
    logger.info(f"[Connections] verify token regenerated for {user_id}")
    return token


def save_facebook_page(user_id: str, page_id: str, page_name: str,
                       page_token: str, profile_id: Optional[str] = None
                       ) -> Dict[str, Any]:
    """Record a connected Page and stash its token.

    The token is merged into the existing blob rather than replacing it, so
    connecting a second Page does not silently disconnect the first.
    """
    page_id = str(page_id).strip()
    if not page_id or not page_token:
        raise ConnectionError_("Missing Page details.", 400, "bad_page")

    # OWNERSHIP FIRST, before a single write. Checking later meant the access
    # token was already saved by the time we refused the Page — leaving a live
    # credential for something this account does not own.
    existing_page = (_client().from_("messenger_pages").select("id, user_id")
                     .eq("page_id", page_id).limit(1).execute().data) or []
    if existing_page and existing_page[0]["user_id"] != user_id:
        # Silently reassigning would route a stranger's messages to a
        # different customer's assistant.
        raise ConnectionError_(
            "That Page is already connected to another SoundInked account.",
            409, "page_taken")

    existing = get_connection(user_id, "facebook")
    secrets_blob: Dict[str, Any] = {}
    config: Dict[str, Any] = {}
    if existing:
        try:
            secrets_blob = decrypt_dict(existing["secret_ciphertext"]) or {}
        except Exception as e:
            logger.warning(f"[Connections] could not read existing FB secrets: {e}")
        # MERGE, never replace. Rebuilding config from scratch here wiped the
        # customer's app_id and webhook_slug the moment they connected a Page —
        # so their webhook stopped working immediately after setup, silently,
        # with the UI still showing everything connected.
        config = dict(existing.get("config") or {})
    tokens: Dict[str, str] = dict(secrets_blob.get("pages") or {})
    tokens[page_id] = page_token
    secrets_blob["pages"] = tokens
    config["page_ids"] = sorted(tokens.keys())

    row = {
        "user_id": user_id,
        "provider": "facebook",
        "status": "active",
        "account_label": page_name or page_id,
        "secret_ciphertext": encrypt_dict(secrets_blob),
        "config": config,
        "updated_at": datetime.now(timezone.utc).isoformat(),
        "last_error": None,
    }
    if existing:
        (_client().from_("user_connections").update(row)
         .eq("user_id", user_id).eq("provider", "facebook").execute())
    else:
        _client().from_("user_connections").insert(row).execute()

    # The routing row. Upsert on page_id: reconnecting the same Page — after a
    # password change, or a token expiry — must refresh it, not fail on the
    # unique constraint.
    page_row = {"user_id": user_id, "page_id": page_id,
                "page_name": page_name or page_id, "enabled": True,
                "last_error": None}
    if profile_id:
        page_row["profile_id"] = profile_id
    if existing_page:
        (_client().from_("messenger_pages").update(page_row)
         .eq("page_id", page_id).execute())
    else:
        _client().from_("messenger_pages").insert(page_row).execute()

    logger.info(f"[Connections] facebook page {page_id} connected for {user_id}")
    return {"status": "connected", "page_id": page_id,
            "page_name": page_row["page_name"]}


def update_messenger_page(user_id: str, page_id: str,
                          enabled: Optional[bool] = None,
                          profile_id: Optional[str] = None,
                          store_conversations: Optional[bool] = None) -> Dict[str, Any]:
    patch: Dict[str, Any] = {}
    if enabled is not None:
        patch["enabled"] = enabled
    if profile_id is not None:
        patch["profile_id"] = profile_id or None
    if store_conversations is not None:
        patch["store_conversations"] = bool(store_conversations)
    if not patch:
        raise ConnectionError_("Nothing to update.", 400, "no_changes")
    res = (_client().from_("messenger_pages").update(patch)
           .eq("user_id", user_id).eq("page_id", str(page_id)).execute())
    if not getattr(res, "data", None):
        raise ConnectionError_("That Page isn't connected.", 404, "not_connected")
    return res.data[0]


def delete_facebook_page(user_id: str, page_id: str) -> None:
    """Disconnect one Page, keeping any others this account has.

    The token is dropped too — a disconnected Page must not leave a working
    credential behind — and the whole connection row goes only once the last
    Page is gone.
    """
    page_id = str(page_id)
    (_client().from_("messenger_pages").delete()
     .eq("user_id", user_id).eq("page_id", page_id).execute())

    existing = get_connection(user_id, "facebook")
    if not existing:
        return
    try:
        tokens = (decrypt_dict(existing["secret_ciphertext"]) or {}).get("pages") or {}
    except Exception:
        tokens = {}
    tokens.pop(page_id, None)

    # Drop the PAGE and its token — never the app. Deleting the whole
    # connection when the last Page went took the App ID, App Secret, Verify
    # Token and webhook slug with it, so disconnecting one Page silently
    # destroyed the entire setup: reconnecting then minted a NEW slug, which
    # no longer matched the URL already pasted into their Facebook app. The
    # customer would have had to notice that on their own.
    blob = {}
    try:
        blob = decrypt_dict(existing["secret_ciphertext"]) or {}
    except Exception:
        pass
    blob["pages"] = tokens
    config = dict(existing.get("config") or {})
    config["page_ids"] = sorted(tokens.keys())
    (_client().from_("user_connections").update({
        "secret_ciphertext": encrypt_dict(blob),   # keeps app_secret + verify_token
        "config": config,                          # keeps app_id + webhook_slug
        "updated_at": datetime.now(timezone.utc).isoformat(),
    }).eq("user_id", user_id).eq("provider", "facebook").execute())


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
