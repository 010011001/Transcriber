"""Facebook Messenger endpoints: the webhook Meta calls, and the flow an owner
uses to connect their Page.

THE WEBHOOK MUST RETURN 200 IMMEDIATELY. Meta redelivers anything it has not
seen acknowledged within a few seconds, and generating a reply takes longer than
that on a normal day. So the handler verifies the signature, hands the payload
to a background task, and answers straight away. Doing the work inline would
turn every slow reply into a duplicate — and a duplicate charge.

SIGNATURE VERIFICATION READS THE RAW BODY. FastAPI will happily parse the JSON
first, but the HMAC is over the exact bytes Meta sent; re-serialising changes
whitespace and key order and the comparison then fails for every request. So
`await request.body()` comes first, and parsing happens after.
"""
import hashlib
import hmac
import json
import logging
from typing import Any, Dict, Optional

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

from app.config import settings
from app.middleware.auth import require_auth
from app.services import messenger_service as ms

logger = logging.getLogger(__name__)

# TWO routers, for the same reason the widget has two. `public_router` is
# called by META — its own servers, no browser, no Origin header — so the
# browser-origin guard must never be attached to it or every inbound message
# would be rejected. Authenticity there comes from the X-Hub-Signature-256
# HMAC instead, which is strictly stronger. `manage_router` is an ordinary
# dashboard surface and keeps the standard guard.
public_router = APIRouter(prefix="/api/messenger", tags=["messenger"])
manage_router = APIRouter(prefix="/api/messenger", tags=["messenger"])

GRAPH = f"https://graph.facebook.com/{settings.FACEBOOK_GRAPH_VERSION}"


def _auth(token: str) -> dict:
    """Bearer header, never a query parameter — httpx logs URLs at INFO, so
    ?access_token=... wrote live credentials into the container logs."""
    return {"Authorization": f"Bearer {token}"}


# ── Meta's webhook ────────────────────────────────────────────────────────

@public_router.get("/webhook", response_class=PlainTextResponse)
async def verify_webhook(request: Request):
    """Meta's one-time handshake: echo hub.challenge if the token matches."""
    params = request.query_params
    if (params.get("hub.mode") == "subscribe"
            and settings.FACEBOOK_VERIFY_TOKEN
            and hmac.compare_digest(params.get("hub.verify_token", ""),
                                    settings.FACEBOOK_VERIFY_TOKEN)):
        logger.info("[Messenger] webhook verified by Meta")
        return PlainTextResponse(params.get("hub.challenge", ""))
    logger.warning("[Messenger] webhook verification refused")
    raise HTTPException(status_code=403, detail="Verification failed")


def _signature_ok_with(secret: str, raw: bytes, header: str) -> bool:
    """HMAC-SHA256 of the RAW body, keyed by a specific app secret.

    Fails CLOSED on a missing secret: an unverified endpoint would let anyone
    on the internet make a customer's Page say anything, on their credits.
    """
    if not secret:
        logger.error("[Messenger] no app secret available — refusing webhook")
        return False
    if not header or not header.startswith("sha256="):
        return False
    expected = hmac.new(secret.encode(), raw, hashlib.sha256).hexdigest()
    return hmac.compare_digest(expected, header.split("=", 1)[1])


def _signature_ok(raw: bytes, header: str) -> bool:
    """The shared endpoint: SoundInked's own app."""
    return _signature_ok_with(settings.FACEBOOK_APP_SECRET, raw, header)


@public_router.post("/webhook")
async def receive_webhook(request: Request, background: BackgroundTasks):
    raw = await request.body()          # BEFORE any parsing — see module docstring
    if not _signature_ok(raw, request.headers.get("X-Hub-Signature-256", "")):
        raise HTTPException(status_code=403, detail="Bad signature")

    try:
        payload = json.loads(raw or b"{}")
    except ValueError:
        raise HTTPException(status_code=400, detail="Malformed payload")

    if payload.get("object") != "page":
        return {"status": "ignored"}

    background.add_task(_process, payload)
    return {"status": "ok"}             # answer NOW; Meta is counting


async def _process(payload: Dict[str, Any]) -> None:
    try:
        answered = await ms.handle_payload(payload)
        if answered:
            logger.info(f"[Messenger] answered {answered} message(s)")
    except Exception as e:
        logger.error(f"[Messenger] payload processing failed: {e}")


# ── per-customer webhook: their own Facebook app ──────────────────────────
#
# The shared /webhook above belongs to SoundInked's own app, for when App
# Review eventually approves it. These routes serve customers who brought their
# own app, which needs no review at all because they own both the app and the
# Page.
#
# The slug identifies WHOSE app is calling before the body is touched, so the
# signature is checked against the right secret rather than guessed at.

def _app_or_404(slug: str) -> dict:
    from app.services.connection_service import facebook_app_by_slug
    app = facebook_app_by_slug(slug)
    if not app:
        # Deliberately the same 403 an unsigned request gets: a 404 here would
        # let anyone probe which slugs exist.
        raise HTTPException(status_code=403, detail="Unknown webhook")
    return app


@public_router.get("/webhook/{slug}", response_class=PlainTextResponse)
async def verify_customer_webhook(slug: str, request: Request):
    """Meta's handshake, against THIS customer's verify token."""
    app = _app_or_404(slug)
    params = request.query_params
    if (params.get("hub.mode") == "subscribe"
            and app["verify_token"]
            and hmac.compare_digest(params.get("hub.verify_token", ""),
                                    app["verify_token"])):
        logger.info(f"[Messenger] webhook verified for user {app['user_id']}")
        return PlainTextResponse(params.get("hub.challenge", ""))
    logger.warning(f"[Messenger] verification refused for slug {slug[:8]}…")
    raise HTTPException(status_code=403, detail="Verification failed")


@public_router.post("/webhook/{slug}")
async def receive_customer_webhook(slug: str, request: Request,
                                   background: BackgroundTasks):
    app = _app_or_404(slug)
    raw = await request.body()          # raw bytes, before any parsing
    if not _signature_ok_with(app["app_secret"], raw,
                              request.headers.get("X-Hub-Signature-256", "")):
        raise HTTPException(status_code=403, detail="Bad signature")

    try:
        payload = json.loads(raw or b"{}")
    except ValueError:
        raise HTTPException(status_code=400, detail="Malformed payload")
    if payload.get("object") != "page":
        return {"status": "ignored"}

    background.add_task(_process, payload)
    return {"status": "ok"}


# ── connecting a Page ─────────────────────────────────────────────────────

class ConnectRequest(BaseModel):
    """What the browser hands back after Facebook Login.

    The short-lived USER token is exchanged server-side; it never lands in the
    database. Only per-Page tokens are stored, encrypted.
    """
    user_access_token: str = Field(..., min_length=20, max_length=1000)


@manage_router.get("/pages")
async def list_pages(user=Depends(require_auth)):
    """Pages this account has connected."""
    from app.services.supabase_client import get_supabase_client
    rows = (get_supabase_client().from_("messenger_pages")
            .select("id, page_id, page_name, enabled, connected_at, "
                    "last_message_at, last_error, store_conversations")
            .eq("user_id", user["sub"]).order("connected_at").execute().data) or []
    return {
        "pages": rows,
        "configured": bool(settings.FACEBOOK_APP_ID),
        # Public by design: an App ID appears in the source of every Facebook
        # login button on the web. The SECRET never leaves the server.
        "app_id": settings.FACEBOOK_APP_ID,
    }


class AvailablePagesRequest(BaseModel):
    user_access_token: str = Field(..., min_length=20, max_length=1000)


@manage_router.post("/available")
async def available_pages(body: AvailablePagesRequest, user=Depends(require_auth)):
    """Pages the person admins, so they can choose which to wire up.

    POST rather than GET because the token is a live credential: a query
    parameter would be written into our own access logs, which is the same leak
    just fixed for outbound Graph calls, one layer up.
    """
    token = body.user_access_token.strip()
    if not token:
        raise HTTPException(status_code=400, detail="Missing token")
    try:
        with httpx.Client(timeout=15) as client:
            r = client.get(f"{GRAPH}/me/accounts",
                           params={"fields": "id,name,access_token"},
                           headers=_auth(token))
        if r.status_code != 200:
            raise HTTPException(status_code=400,
                                detail="Facebook refused that token.")
        return {"pages": [{"id": p["id"], "name": p.get("name") or p["id"]}
                          for p in (r.json().get("data") or [])]}
    except HTTPException:
        raise
    except Exception as e:
        logger.warning(f"[Messenger] /me/accounts failed: {e}")
        raise HTTPException(status_code=502, detail="Could not reach Facebook.")


class SelectPageRequest(BaseModel):
    user_access_token: str = Field(..., min_length=20, max_length=1000)
    page_id: str = Field(..., min_length=1, max_length=64)
    profile_id: Optional[str] = None


class FacebookAppRequest(BaseModel):
    """A customer's own Facebook app.

    Needs no App Review: they own the app and they own the Page, and Meta only
    gates messaging Pages you do NOT own.
    """
    app_id: str = Field(..., min_length=5, max_length=40)
    app_secret: str = Field(..., min_length=16, max_length=200)
    verify_token: str = Field(..., min_length=8, max_length=200)


@manage_router.get("/app")
async def get_app(request: Request, user=Depends(require_auth)):
    """What the owner has configured, plus the URL to paste into Facebook."""
    from app.services.connection_service import facebook_app_for_user
    info = facebook_app_for_user(user["sub"])
    slug = info.get("webhook_slug")
    base = str(request.base_url).rstrip("/")
    return {
        **info,
        "webhook_url": f"{base}/api/messenger/webhook/{slug}" if slug else "",
        # The platform app, if this deployment has one configured — that is the
        # three-click route and it needs no developer console at all.
        "platform_app_available": bool(settings.FACEBOOK_APP_ID),
    }


@manage_router.post("/app")
async def save_app(body: FacebookAppRequest, user=Depends(require_auth)):
    from app.services.connection_service import save_facebook_app, ConnectionError_
    try:
        return save_facebook_app(user["sub"], body.app_id, body.app_secret,
                                 body.verify_token)
    except ConnectionError_ as e:
        raise HTTPException(status_code=e.status_code,
                            detail={"code": e.code, "message": str(e)})


class ManualPageRequest(BaseModel):
    """Connect by pasting a Page Access Token.

    The OAuth button is the nicer flow and it is coming, but it cannot work
    until Meta approves pages_messaging — which takes weeks and needs business
    verification. This path needs neither, so a Page can be connected today.

    It is also the same shape the Cal.com connector already uses, and there for
    the same reason its hand-typed field never goes away: a setup route that
    depends on someone else's approval queue must not be the only one.
    """
    page_access_token: str = Field(..., min_length=20, max_length=1000)
    profile_id: Optional[str] = None


@manage_router.post("/connect-token")
async def connect_with_token(body: ManualPageRequest, user=Depends(require_auth)):
    """Verify a pasted Page token, subscribe the Page, then store it.

    The token is checked against Facebook BEFORE anything is written, so a typo
    fails here rather than silently inside a customer's first real conversation
    — the lesson Cal.com's _assert_event_type_bookable already encodes.
    """
    token = body.page_access_token.strip()

    # WHOSE app should this token belong to? A customer who brought their own
    # gets checked against theirs; everyone else against the platform app. Using
    # the wrong one would reject a perfectly good token with "wrong app", which
    # is the most confusing failure available here.
    from app.services.connection_service import facebook_app_for_user
    from app.services.connection_service import facebook_app_by_slug
    own = facebook_app_for_user(user["sub"])
    if own.get("app_id") and own.get("has_secret"):
        creds = facebook_app_by_slug(own["webhook_slug"]) or {}
        expect_app_id, app_secret = creds.get("app_id", ""), creds.get("app_secret", "")
    else:
        expect_app_id, app_secret = settings.FACEBOOK_APP_ID, settings.FACEBOOK_APP_SECRET

    if not expect_app_id or not app_secret:
        raise HTTPException(status_code=503, detail={
            "code": "not_configured",
            "message": "Add your Facebook App ID and Secret above first."})
    try:
        # IDENTIFY THE PAGE VIA debug_token, NOT /me.
        #
        # /me on a Page token needs pages_read_engagement, which a token minted
        # for messaging does not carry — so a perfectly good token came back
        # "(#100) ... requires the pages_read_engagement permission" and the
        # owner was told their token was rejected. debug_token is inspected
        # with the APP's own credentials instead, so it needs nothing from the
        # Page, and it answers three questions at once: is this token valid, is
        # it a PAGE token, and was it issued for OUR app.
        #
        # That last one matters. Without it, a token minted by somebody else's
        # Facebook app would be accepted here and then silently never deliver,
        # because Meta routes messages to the app that owns the subscription.
        with httpx.Client(timeout=15) as client:
            dbg = client.get(
                f"{GRAPH}/debug_token",
                params={"input_token": token,
                        "access_token": f"{expect_app_id}|{app_secret}"},
            )
        if dbg.status_code != 200:
            raise HTTPException(status_code=400, detail={
                "code": "token_rejected",
                "message": "Facebook couldn't read that token. Check you copied "
                           "the whole thing — it's long and starts with EAA."})
        info = (dbg.json() or {}).get("data") or {}

        if not info.get("is_valid"):
            raise HTTPException(status_code=400, detail={
                "code": "token_invalid",
                "message": "Facebook says that token is no longer valid. Generate "
                           "a fresh one and paste it again."})
        if str(info.get("app_id") or "") != str(expect_app_id):
            raise HTTPException(status_code=400, detail={
                "code": "wrong_app",
                "message": "That token was created by a different Facebook app, so "
                           "messages would never reach us. Generate it from the app "
                           "whose webhook points at SoundInked."})
        if (info.get("type") or "").upper() != "PAGE":
            raise HTTPException(status_code=400, detail={
                "code": "not_a_page_token",
                "message": "That's a user token, not a Page token. In Messenger → "
                           "Access Tokens, pick your Page first, then click "
                           "Generate Token next to it."})

        page_id = str(info.get("profile_id") or "")
        if not page_id:
            raise HTTPException(status_code=400, detail={
                "code": "no_page_on_token",
                "message": "That token isn't tied to a Page. Generate it from the "
                           "Page row in Messenger → Access Tokens."})

        # The name is cosmetic, so a permission problem here must not block
        # setup — the Page id is a perfectly usable label.
        page_name = ""
        try:
            with httpx.Client(timeout=10) as client:
                pr = client.get(f"{GRAPH}/{page_id}", params={"fields": "name"},
                                headers=_auth(token))
            if pr.status_code == 200:
                page_name = (pr.json() or {}).get("name") or ""
        except Exception:
            pass

        # Subscribe BEFORE recording, so a stored Page is always a live one.
        with httpx.Client(timeout=15) as client:
            sub = client.post(f"{GRAPH}/{page_id}/subscribed_apps",
                              params={"subscribed_fields": "messages,messaging_postbacks"},
                              headers=_auth(token))
        if sub.status_code != 200:
            logger.warning(f"[Messenger] subscribe failed: {sub.text[:200]}")
            raise HTTPException(status_code=400, detail={
                "code": "subscribe_failed",
                "message": "The token works, but Facebook wouldn't subscribe the "
                           "Page. Make sure the token has pages_messaging and "
                           "pages_manage_metadata permissions."})

        from app.services.connection_service import save_facebook_page
        from app.services.connection_service import ConnectionError_
        try:
            return save_facebook_page(user["sub"], page_id, page_name, token,
                                      body.profile_id)
        except ConnectionError_ as e:
            raise HTTPException(status_code=e.status_code,
                                detail={"code": e.code, "message": str(e)})
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[Messenger] token connect failed: {e}")
        raise HTTPException(status_code=502, detail={
            "code": "facebook_unreachable",
            "message": "Couldn't reach Facebook just then. Please try again."})


@manage_router.post("/connect")
async def connect_page(body: SelectPageRequest, user=Depends(require_auth)):
    """Wire one Page to this account.

    Three things have to happen together, and the order matters: get the Page's
    own token, subscribe that Page to our webhook, and only then record it. A
    Page recorded but not subscribed looks connected and silently never
    receives anything.
    """
    if not settings.FACEBOOK_APP_ID or not settings.FACEBOOK_APP_SECRET:
        raise HTTPException(status_code=503, detail={
            "code": "not_configured",
            "message": "Facebook is not configured on this server."})

    user_id = user["sub"]
    try:
        with httpx.Client(timeout=15) as client:
            accounts = client.get(f"{GRAPH}/me/accounts",
                                  params={"fields": "id,name,access_token"},
                                  headers=_auth(body.user_access_token))
        if accounts.status_code != 200:
            raise HTTPException(status_code=400, detail={
                "code": "facebook_rejected",
                "message": "Facebook refused that login. Try connecting again."})

        page = next((p for p in (accounts.json().get("data") or [])
                     if str(p.get("id")) == body.page_id), None)
        if not page or not page.get("access_token"):
            raise HTTPException(status_code=403, detail={
                "code": "not_an_admin",
                "message": "You don't appear to manage that Page."})

        page_token = page["access_token"]

        # Subscribe BEFORE recording, so a stored Page is always a live one.
        with httpx.Client(timeout=15) as client:
            sub = client.post(
                f"{GRAPH}/{body.page_id}/subscribed_apps",
                params={"subscribed_fields": "messages,messaging_postbacks"},
                headers=_auth(page_token),
            )
        if sub.status_code != 200:
            logger.warning(f"[Messenger] subscribe failed: {sub.text[:200]}")
            raise HTTPException(status_code=400, detail={
                "code": "subscribe_failed",
                "message": "Facebook wouldn't subscribe that Page. Check you're "
                           "an admin of it, then try again."})

        from app.services.connection_service import save_facebook_page
        return save_facebook_page(user_id, body.page_id,
                                  page.get("name") or body.page_id,
                                  page_token, body.profile_id)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"[Messenger] connect failed: {e}")
        raise HTTPException(status_code=500, detail={
            "code": "connect_failed",
            "message": "Could not connect that Page. Please try again."})


class PageSettings(BaseModel):
    enabled: Optional[bool] = None
    profile_id: Optional[str] = None
    # Off by default. These are the owner's VISITORS' messages — they are the
    # data controller, so retaining them is their decision to make and their
    # duty to disclose.
    store_conversations: Optional[bool] = None


@manage_router.put("/pages/{page_id}")
async def update_page(page_id: str, body: PageSettings, user=Depends(require_auth)):
    from app.services.connection_service import update_messenger_page
    return update_messenger_page(user["sub"], page_id, body.enabled,
                                 body.profile_id, body.store_conversations)


@manage_router.delete("/pages/{page_id}")
async def disconnect_page(page_id: str, user=Depends(require_auth)):
    from app.services.connection_service import delete_facebook_page
    delete_facebook_page(user["sub"], page_id)
    return {"status": "disconnected"}


# ── Meta requires this to approve the app ─────────────────────────────────

@public_router.post("/data-deletion")
async def data_deletion(request: Request):
    """Facebook's data deletion callback.

    Meta requires a working endpoint before it will approve pages_messaging.
    Everything we hold for a Messenger user is their conversation in Redis
    under a 24h TTL, so honouring this is genuinely just dropping those keys.
    The signed_request is verified with the app secret; an unverified one would
    let anyone erase anyone's thread.
    """
    form = await request.form()
    signed = str(form.get("signed_request") or "")
    psid = _psid_from_signed_request(signed)
    if not psid:
        raise HTTPException(status_code=400, detail="Invalid signed_request")

    removed = 0
    try:
        client = ms._redis()
        for prefix in (ms.SESSION_PREFIX, ms.HISTORY_PREFIX):
            for key in client.scan_iter(match=f"{prefix}*:{psid}", count=500):
                client.delete(key)
                removed += 1
    except Exception as e:
        logger.warning(f"[Messenger] deletion sweep failed: {e}")

    logger.info(f"[Messenger] deletion request for {psid}: {removed} key(s)")
    return {"url": "https://soundinked.com/privacy", "confirmation_code": psid[:32]}


def _psid_from_signed_request(signed: str) -> str:
    """Verify Meta's signed_request and return the user id inside it."""
    import base64
    if not signed or "." not in signed or not settings.FACEBOOK_APP_SECRET:
        return ""
    try:
        sig_b64, payload_b64 = signed.split(".", 1)
        pad = lambda s: s + "=" * (-len(s) % 4)
        sig = base64.urlsafe_b64decode(pad(sig_b64))
        expected = hmac.new(settings.FACEBOOK_APP_SECRET.encode(),
                            payload_b64.encode(), hashlib.sha256).digest()
        if not hmac.compare_digest(sig, expected):
            return ""
        data = json.loads(base64.urlsafe_b64decode(pad(payload_b64)))
        return str(data.get("user_id") or "")
    except Exception:
        return ""
