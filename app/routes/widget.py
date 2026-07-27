"""Embeddable support widget (Web Assistant) routes.

TWO audiences, deliberately kept in separate routers with different security
postures — mixing them is how an anonymous endpoint accidentally inherits an
owner's privileges:

  /api/widget/*   PUBLIC. Anonymous visitors on the customer's own website.
                  No auth, no cookies, CORS open (see the widget CORS
                  middleware in app/main.py). Gated instead by the signed
                  visitor token + the abuse layers in widget_service.

  /api/widgets/*  OWNER. The Pro customer managing their own widget from the
                  SoundInked dashboard. Normal cookie auth + browser-origin
                  guard, same as every other settings surface.

The public routes never accept a user_id, owner_id or widget_id from the
caller: those come from the SIGNED token only. That is what stops a visitor
pointing a conversation at someone else's assistant or spending their credits.
"""
import json
import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from app.middleware.auth import require_auth
from app.services import widget_service as ws
from app.services.widget_service import WidgetError

logger = logging.getLogger(__name__)

public_router = APIRouter(prefix="/api/widget", tags=["widget"])
manage_router = APIRouter(prefix="/api/widgets", tags=["widget-admin"])


def _fail(e: WidgetError) -> HTTPException:
    return HTTPException(status_code=e.status_code, detail={"code": e.code, "message": str(e)})


def _origin_of(request: Request) -> str:
    """The browser's Origin. Falls back to the Referer's scheme+host, because
    some browsers omit Origin on same-site POSTs."""
    origin = request.headers.get("origin") or ""
    if origin:
        return origin
    referer = request.headers.get("referer") or ""
    if referer:
        try:
            from urllib.parse import urlparse
            p = urlparse(referer)
            if p.scheme and p.netloc:
                return f"{p.scheme}://{p.netloc}"
        except Exception:
            pass
    return ""


# ── PUBLIC (anonymous visitors) ───────────────────────────────────────────

class SessionRequest(BaseModel):
    public_key: str = Field(..., min_length=8, max_length=128)


@public_router.post("/session")
async def widget_session(body: SessionRequest, request: Request):
    """Open a conversation. Returns a short-lived signed visitor token plus the
    owner's greeting and theme, so the widget can render before the first turn."""
    try:
        return ws.start_session(body.public_key.strip(), _origin_of(request))
    except WidgetError as e:
        raise _fail(e)


class ChatRequest(BaseModel):
    token: str = Field(..., min_length=8, max_length=4096)
    message: str = Field(..., min_length=1)


@public_router.post("/chat")
async def widget_chat(body: ChatRequest, request: Request):
    """One visitor message -> one assistant reply."""
    try:
        return await ws.run_chat_turn(body.token, body.message, _origin_of(request))
    except WidgetError as e:
        raise _fail(e)
    except Exception as e:
        logger.error(f"[Widget] chat turn crashed: {e}")
        raise HTTPException(
            status_code=500,
            detail={"code": "internal", "message": "Sorry — something went wrong."},
        )


class CapacityRequest(BaseModel):
    public_key: str = Field(..., min_length=8, max_length=128)


@public_router.post("/capacity")
async def widget_capacity(body: CapacityRequest, request: Request):
    """Can this visitor start a spoken conversation right now?

    Asked BEFORE the mic button is drawn so it can render disabled with an
    honest reason. A button that fails on click is worse than one that was
    never offered, and text chat is always available underneath.
    """
    config = ws.get_widget_by_public_key(body.public_key.strip())
    if not config or not config.get("enabled"):
        return {"available": False, "reason": "off"}
    if not ws.origin_allowed(config, _origin_of(request)):
        return {"available": False, "reason": "off"}
    return ws.voice_capacity(config)


@public_router.post("/close")
async def widget_close(request: Request):
    """End a conversation (sent as an unload beacon).

    Reads the RAW body instead of declaring a Pydantic model, because the
    beacon must be sent as text/plain: that content type is CORS-safelisted, so
    the request goes out without a preflight. With application/json the browser
    preflights first, and a preflight begun during page unload is routinely
    abandoned — which is why this endpoint was never reached in production.

    Best-effort by design: a visitor who closes the tab without this still gets
    swept, and a failure here must never surface as an error in their browser.
    """
    try:
        raw = await request.body()
        token = (json.loads(raw.decode() or "{}") or {}).get("token", "")
    except Exception:
        token = ""

    payload = ws.verify_visitor_token(token) if token else None
    if not payload:
        return {"closed": False}
    try:
        return ws.close_session(payload["v"])
    except Exception as e:
        logger.warning(f"[Widget] close failed: {e}")
        return {"closed": False}


# ── OWNER (dashboard) ─────────────────────────────────────────────────────

def _public_view(row: Dict[str, Any]) -> Dict[str, Any]:
    """Owner-facing shape. public_key IS included — the owner needs it for the
    snippet; it is not a secret."""
    return {
        "id": row.get("id"),
        "profile_id": row.get("profile_id"),
        "public_key": row.get("public_key"),
        "enabled": row.get("enabled"),
        "allowed_origins": row.get("allowed_origins") or [],
        "voice_enabled": row.get("voice_enabled"),
        "store_conversations": row.get("store_conversations"),
        "daily_conversation_cap": row.get("daily_conversation_cap"),
        "voice_daily_cap": row.get("voice_daily_cap"),
        "theme": row.get("theme") or {},
        "created_at": row.get("created_at"),
    }


@manage_router.get("")
async def list_my_widgets(user=Depends(require_auth)):
    return {"widgets": [_public_view(w) for w in ws.list_widgets(user["sub"])]}


class CreateWidgetRequest(BaseModel):
    profile_id: str = Field(..., min_length=8, max_length=64)


@manage_router.post("")
async def create_my_widget(body: CreateWidgetRequest, user=Depends(require_auth)):
    """Create a widget for one of the caller's own voice profiles."""
    from app.services.access_control import can_access, Service
    from app.services.user_service import get_user_profile
    try:
        profile = get_user_profile(user["sub"])
    except Exception:
        profile = {"subscription_tier": "free"}
    if not can_access(profile, Service.VOICE_AGENT):
        raise HTTPException(status_code=403, detail={
            "code": "not_entitled",
            "message": "The website assistant is available on the Pro plan or during your free trial.",
            "upgrade_url": "/pricing",
        })

    # The profile must belong to the caller — otherwise a widget could be
    # pointed at someone else's assistant and billed to this account.
    from app.services.supabase_client import get_supabase_client
    res = (
        get_supabase_client()
        .from_("assistant_profiles")
        .select("id, mode")
        .eq("id", body.profile_id)
        .eq("user_id", user["sub"])
        .limit(1)
        .execute()
    )
    rows = getattr(res, "data", None) or []
    if not rows or rows[0].get("mode") != "voice":
        raise HTTPException(status_code=404, detail={
            "code": "profile_not_found", "message": "Voice profile not found."})

    try:
        return _public_view(ws.create_widget(user["sub"], body.profile_id))
    except WidgetError as e:
        raise _fail(e)


class UpdateWidgetRequest(BaseModel):
    enabled: Optional[bool] = None
    allowed_origins: Optional[List[str]] = None
    voice_enabled: Optional[bool] = None
    store_conversations: Optional[bool] = None
    daily_conversation_cap: Optional[int] = Field(default=None, ge=1, le=100000)
    voice_daily_cap: Optional[int] = Field(default=None, ge=0, le=100000)
    theme: Optional[Dict[str, Any]] = None


@manage_router.patch("/{widget_id}")
async def update_my_widget(widget_id: str, body: UpdateWidgetRequest, user=Depends(require_auth)):
    fields = {k: v for k, v in body.model_dump().items() if v is not None}
    if "allowed_origins" in fields:
        fields["allowed_origins"] = _clean_origins(fields["allowed_origins"])
    try:
        return _public_view(ws.update_widget(user["sub"], widget_id, fields))
    except WidgetError as e:
        raise _fail(e)


def _clean_origins(origins: List[str]) -> List[str]:
    """Normalize to scheme://host, reject anything that isn't a real http(s)
    origin. A malformed entry that silently never matches would look to the
    owner like the widget is broken on their site."""
    from urllib.parse import urlparse
    cleaned = []
    for raw in origins[:20]:
        value = (raw or "").strip().rstrip("/")
        if not value:
            continue
        if "://" not in value:
            value = f"https://{value}"
        p = urlparse(value)
        if p.scheme not in ("http", "https") or not p.netloc:
            raise HTTPException(status_code=422, detail={
                "code": "bad_origin",
                "message": f"'{raw}' is not a valid website address.",
            })
        cleaned.append(f"{p.scheme}://{p.netloc}".lower())
    return sorted(set(cleaned))


class PreviewTurn(BaseModel):
    role: str
    text: str


class PreviewRequest(BaseModel):
    message: str = Field(..., min_length=1)
    history: Optional[List[PreviewTurn]] = None


@manage_router.post("/{widget_id}/preview")
async def preview_widget(widget_id: str, body: PreviewRequest, user=Depends(require_auth)):
    """Try the assistant from inside the dashboard, before publishing it.

    Owner-authenticated rather than going through the anonymous widget path:
    that would require trusting an Origin header, which is spoofable outside a
    browser and would let anyone holding a public_key spend this owner's credits.
    """
    try:
        return await ws.run_preview_turn(
            user["sub"], widget_id, body.message,
            [t.model_dump() for t in (body.history or [])],
        )
    except WidgetError as e:
        raise _fail(e)
    except Exception as e:
        logger.error(f"[Widget] preview crashed: {e}")
        raise HTTPException(status_code=500, detail={
            "code": "internal", "message": "Sorry — something went wrong."})


@manage_router.post("/{widget_id}/rotate-key")
async def rotate_my_widget_key(widget_id: str, user=Depends(require_auth)):
    """Issue a new public key. The old snippet stops working immediately — this
    is the remedy when a key is being abused on a site you don't control."""
    try:
        return _public_view(ws.rotate_public_key(user["sub"], widget_id))
    except WidgetError as e:
        raise _fail(e)


@manage_router.delete("/{widget_id}")
async def delete_my_widget(widget_id: str, user=Depends(require_auth)):
    ws.delete_widget(user["sub"], widget_id)
    return {"deleted": True}


@manage_router.get("/{widget_id}/stats")
async def my_widget_stats(widget_id: str, days: int = 30, user=Depends(require_auth)):
    """Aggregate day counters — no conversation content, no visitor identity."""
    try:
        return {"stats": ws.get_widget_stats(user["sub"], widget_id, min(max(days, 1), 90))}
    except WidgetError as e:
        raise _fail(e)
